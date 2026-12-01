import json
import math
import time
import requests
from pathlib     import Path
from typing      import Any, Optional
from datetime    import datetime, timezone
from collections import Counter, defaultdict

class GiveawayBoatsClient:
  API_URL          = "https://giveaway.boats/api/giveaways"
  PAGE_DELAY       = 0.25
  ENTRIES_PER_PAGE = 10

  def __init__(self, session:requests.Session, timeout:int = 15) -> None:
    self.session = session
    self.timeout = timeout

  def fetch_all(self) -> tuple[list[dict[str, Any]], int]:
    all_giveaways:list[dict[str, Any]] = []
    reported_total                     = 0
    total_pages                        = 1
    page                               = 1

    while page <= total_pages:
      data = self.fetch_page(page)
      if data is None:
        break

      if page == 1:
        reported_total = int(data.get("total", 0))
        total_pages    = max(1, math.ceil(reported_total / self.ENTRIES_PER_PAGE))
        print(f"[giveaway.boats] Total reported giveaways: {reported_total} ({total_pages} pages)")

      entries = data.get("giveaways") or []
      if not entries:
        break

      all_giveaways.extend(entries)
      print(f"[giveaway.boats] Fetched page {page}/{total_pages} ({len(all_giveaways)} entries)")

      page += 1
      time.sleep(self.PAGE_DELAY)

    return all_giveaways, reported_total

  def fetch_page(self, page:int) -> Optional[dict[str, Any]]:
    for attempt in range(3):
      try:
        response = self.session.get(self.API_URL, params = {"page": page}, timeout = self.timeout)
        if response.status_code == 429:
          retry_after = float(response.headers.get("Retry-After", 5))
          print(f"[giveaway.boats] Rate limited on page {page}. Sleeping {retry_after}s...")
          time.sleep(retry_after + 0.5)
          continue
        response.raise_for_status()
        return response.json()
      except requests.RequestException as exception:
        if attempt == 2:
          raise RuntimeError(f"Failed fetching giveaway.boats page {page}: {exception}") from exception
        time.sleep(2 * (attempt + 1))

    return None

class DiscordClient:
  INVITE_API_URL = "https://discord.com/api/v8/invites/{code}"
  REQUEST_DELAY  = 1.25
  MAX_DELAY      = 3.0

  def __init__(self, session:requests.Session, timeout:int = 15) -> None:
    self.session = session
    self.timeout = timeout
    self.delay   = self.REQUEST_DELAY

  @staticmethod
  def build_cdn_url(endpoint:str, guild_id:str, asset_hash:Optional[str]) -> Optional[str]:
    if not asset_hash:
      return None
    extension = "gif" if asset_hash.startswith("a_") else "png"
    return f"https://cdn.discordapp.com/{endpoint}/{guild_id}/{asset_hash}.{extension}"

  def fetch_invite(self, invite_code:str) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    url = self.INVITE_API_URL.format(code = invite_code)

    for attempt in range(5):
      try:
        response = self.session.get(url, timeout = self.timeout)

        if response.status_code == 429:
          retry_after = response.headers.get("Retry-After")
          if retry_after is None:
            try:
              retry_after = response.json().get("retry_after", 5)
            except ValueError:
              retry_after = 5
          wait_time  = float(retry_after) + 0.5
          self.delay = min(self.MAX_DELAY, self.delay + 0.25)
          print(f"[Discord] 429 Rate limit on '{invite_code}'. Sleeping {wait_time:.2f}s (delay -> {self.delay:.2f}s)...")
          time.sleep(wait_time)
          continue

        remaining   = response.headers.get("X-RateLimit-Remaining")
        reset_after = response.headers.get("X-RateLimit-Reset-After")
        if remaining == "0" and reset_after:
          time.sleep(max(self.delay, float(reset_after) + 0.25))
        else:
          time.sleep(self.delay)

        if response.status_code == 404:
          return None, "expired_or_unknown_invite"

        if response.status_code >= 400:
          return None, f"http_{response.status_code}"

        return response.json(), None

      except requests.RequestException as exception:
        if attempt == 4:
          return None, f"request_error: {exception}"
        time.sleep(2 * (attempt + 1))

    return None, "max_retries_exceeded"

class HistoryTracker:
  def __init__(self, file_path:Path) -> None:
    self.file_path                         = file_path
    self.data:dict[str, Any]               = self.load()
    self.servers:dict[str, dict[str, Any]] = self.data.setdefault("servers", {})

  def load(self) -> dict[str, Any]:
    if not self.file_path.exists():
      return {"servers": {}}
    with self.file_path.open("r", encoding = "utf-8") as file:
      return json.load(file)

  def reset_inactive(self, active_guild_ids:set[str]) -> None:
    for guild_id, history_entry in self.servers.items():
      if guild_id not in active_guild_ids:
        history_entry["last_active_prizes"] = {}

  def update_server(self, guild_id:str, name:Optional[str], active_prizes:list[str], timestamp:str) -> int:
    current_counter  = Counter(active_prizes)
    previous_entry   = self.servers.get(guild_id, {"total_giveaways_done": 0, "last_active_prizes": {}})
    previous_counter = Counter(previous_entry.get("last_active_prizes", {}))

    new_giveaways     = current_counter - previous_counter
    newly_added_count = sum(new_giveaways.values())
    cumulative_total  = previous_entry.get("total_giveaways_done", 0) + newly_added_count

    self.servers[guild_id] = {
      "name":                 name,
      "total_giveaways_done": cumulative_total,
      "last_active_prizes":   dict(current_counter),
      "last_seen_utc":        timestamp,
    }

    return cumulative_total

  def save(self) -> None:
    self.file_path.parent.mkdir(parents = True, exist_ok = True)
    with self.file_path.open("w", encoding = "utf-8") as file:
      json.dump(self.data, file, indent = 2, ensure_ascii = False)

class SnapshotAnalyzer:
  USER_AGENT  = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
  DATE_FORMAT = "%Y-%m-%d_%H-%M-%S"

  def __init__(self, snapshots_dir:Path = Path("./snapshots"), history_file:Path = Path("./history.json")) -> None:
    self.snapshots_dir   = snapshots_dir
    self.session         = self.create_session()
    self.giveaway_client = GiveawayBoatsClient(self.session)
    self.discord_client  = DiscordClient(self.session)
    self.history         = HistoryTracker(history_file)

  def create_session(self) -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": self.USER_AGENT, "Accept": "application/json"})
    return session

  def resolve_invites(self, unique_codes:list[str]) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    print(f"[Discord] Resolving {len(unique_codes)} unique invite codes...")
    invite_cache:dict[str, dict[str, Any]] = {}
    unresolved_invites:dict[str, str]      = {}

    for index, code in enumerate(unique_codes, start = 1):
      data, error = self.discord_client.fetch_invite(code)
      if error:
        unresolved_invites[code] = error
      elif data is not None:
        invite_cache[code] = data

      if index % 25 == 0 or index == len(unique_codes):
        print(f"[Discord] Resolved {index}/{len(unique_codes)} invites ({len(unresolved_invites)} invalid/expired)")

    return invite_cache, unresolved_invites

  def group_by_guild(self, giveaways:list[dict[str, Any]], invite_cache:dict[str, dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]], dict[str, list[str]]]:
    grouped_guilds:dict[str, dict[str, Any]] = {}
    guild_prizes:dict[str, list[str]]        = defaultdict(list)
    guild_invite_codes:dict[str, list[str]]  = defaultdict(list)

    for entry in giveaways:
      code        = (entry.get("inviteCode") or "").strip()
      prize       = (entry.get("prize") or "").strip()
      invite_data = invite_cache.get(code)
      if not invite_data:
        continue

      guild = invite_data.get("guild")
      if not guild or not guild.get("id"):
        continue

      guild_id = guild["id"]
      profile  = invite_data.get("profile") or {}

      if code not in guild_invite_codes[guild_id]:
        guild_invite_codes[guild_id].append(code)
      if prize:
        guild_prizes[guild_id].append(prize)

      icon_hash   = guild.get("icon") or profile.get("icon_hash")
      banner_hash = guild.get("banner")
      splash_hash = guild.get("splash")
      vanity_code = guild.get("vanity_url_code")

      member_count = profile.get("member_count") if profile.get("member_count") is not None else invite_data.get("approximate_member_count")
      online_count = profile.get("online_count") if profile.get("online_count") is not None else invite_data.get("approximate_presence_count")

      premium_tier          = guild.get("premium_tier")               if guild.get("premium_tier")               is not None else profile.get("premium_tier",               0)
      premium_subscriptions = guild.get("premium_subscription_count") if guild.get("premium_subscription_count") is not None else profile.get("premium_subscription_count", 0)

      grouped_guilds[guild_id] = {
        "guild_id":      guild_id,
        "name":          guild.get("name") or profile.get("name"),
        "description":   guild.get("description") or profile.get("description"),
        "member_count":  member_count,
        "online_count":  online_count,
        "boost_level":   premium_tier,
        "server_boosts": premium_subscriptions,
        "vanity_url":    f"https://discord.gg/{vanity_code}" if vanity_code else None,
        "icon_url":      self.discord_client.build_cdn_url("icons",    guild_id, icon_hash),
        "banner_url":    self.discord_client.build_cdn_url("banners",  guild_id, banner_hash),
        "splash_url":    self.discord_client.build_cdn_url("splashes", guild_id, splash_hash),
      }

    return grouped_guilds, guild_prizes, guild_invite_codes

  def build_server_list(self, grouped_guilds:dict[str, dict[str, Any]], guild_prizes:dict[str, list[str]], guild_invite_codes:dict[str, list[str]], timestamp:str) -> list[dict[str, Any]]:
    self.history.reset_inactive(set(grouped_guilds.keys()))
    server_list:list[dict[str, Any]] = []

    for guild_id, server_info in grouped_guilds.items():
      active_prizes    = guild_prizes[guild_id]
      cumulative_total = self.history.update_server(guild_id, server_info["name"], active_prizes, timestamp)
      invite_urls      = [f"https://discord.gg/{code}" for code in guild_invite_codes[guild_id]]

      server_list.append({ **server_info,
        "invite_url":             server_info["vanity_url"] or invite_urls[0],
        "all_invite_urls":        invite_urls,
        "giveaways_done":         cumulative_total,
        "active_giveaways_count": len(active_prizes),
        "active_prizes":          active_prizes,
      })

    server_list.sort(key = lambda server: (server["giveaways_done"], server["active_giveaways_count"], server["member_count"] or 0), reverse = True)
    return server_list

  def save_snapshot(self, path:Path, payload:dict[str, Any]) -> None:
    path.parent.mkdir(parents = True, exist_ok = True)
    with path.open("w", encoding = "utf-8") as file:
      json.dump(payload, file, indent = 2, ensure_ascii = False)

  def run(self) -> Path:
    now_utc   = datetime.now(timezone.utc)
    timestamp = now_utc.isoformat()
    date_str  = now_utc.strftime(self.DATE_FORMAT)

    giveaways, reported_total            = self.giveaway_client.fetch_all()
    unique_codes                         = sorted({entry["inviteCode"].strip() for entry in giveaways if entry.get("inviteCode")})
    invite_cache, unresolved_invites     = self.resolve_invites(unique_codes)
    grouped_guilds, prizes, invite_codes = self.group_by_guild(giveaways, invite_cache)
    server_list                          = self.build_server_list(grouped_guilds, prizes, invite_codes, timestamp)

    self.history.save()

    snapshot_payload = {
      "generated_at_utc":          timestamp,
      "reported_total_giveaways":  reported_total,
      "scraped_giveaways_count":   len(giveaways),
      "unique_invite_codes_count": len(unique_codes),
      "resolved_servers_count":    len(server_list),
      "unresolved_invites_count":  len(unresolved_invites),
      "unresolved_invites":        unresolved_invites,
      "servers":                   server_list,
    }

    snapshot_path = self.snapshots_dir / f"snapshot-{date_str}.json"
    self.save_snapshot(snapshot_path, snapshot_payload)
    print(f"[Done] Saved {len(server_list)} servers to {snapshot_path}")
    return snapshot_path

if __name__ == "__main__":
  SnapshotAnalyzer().run()