import json
import shutil
from pathlib  import Path
from typing   import Any, Optional
from datetime import datetime, timezone

class SnapshotLoader:
  def __init__(self, snapshots_dir:Path = Path("./snapshots")) -> None:
    self.snapshots_dir = snapshots_dir

  def get_latest_path(self) -> Path:
    if not self.snapshots_dir.exists():
      raise FileNotFoundError(f"Snapshots directory not found: {self.snapshots_dir}")

    snapshots = sorted(self.snapshots_dir.glob("snapshot-*.json"), key = lambda path: path.name)
    if not snapshots:
      raise FileNotFoundError(f"No snapshot files found in: {self.snapshots_dir}")

    return snapshots[-1]

  def load(self, snapshot_path:Optional[Path] = None) -> tuple[Path, dict[str, Any]]:
    target_path = snapshot_path or self.get_latest_path()
    with target_path.open("r", encoding = "utf-8") as file:
      return target_path, json.load(file)

class BackupManager:
  DATE_FORMAT = "%Y-%m-%d_%H-%M-%S"

  def __init__(self, backlog_dir:Path = Path("./backlog")) -> None:
    self.backlog_dir = backlog_dir

  def backup_if_exists(self, target_file:Path) -> Optional[Path]:
    if not target_file.exists():
      return None

    self.backlog_dir.mkdir(parents = True, exist_ok = True)
    timestamp   = datetime.now(timezone.utc).strftime(self.DATE_FORMAT)
    backup_path = self.backlog_dir / f"{target_file.stem}-{timestamp}{target_file.suffix}"

    counter = 1
    while backup_path.exists():
      backup_path = self.backlog_dir / f"{target_file.stem}-{timestamp}_{counter}{target_file.suffix}"
      counter += 1

    shutil.copy2(target_file, backup_path)
    return backup_path

class MarkdownFormatter:
  TOP_SPOTLIGHT_LIMIT = 3
  VISIBLE_LIST_LIMIT  = 50

  @staticmethod
  def clean_text(text:Optional[str]) -> str:
    if not text:
      return ""
    return " ".join(text.split())

  @staticmethod
  def escape_markdown(text:Optional[str]) -> str:
    cleaned = MarkdownFormatter.clean_text(text)
    for character in ("\\", "|", "[", "]"):
      cleaned = cleaned.replace(character, f"\\{character}")
    return cleaned

  @staticmethod
  def escape_html(text:Optional[str]) -> str:
    cleaned = MarkdownFormatter.clean_text(text)
    cleaned = cleaned.replace("&", "&amp;")
    cleaned = cleaned.replace("<", "&lt;")
    cleaned = cleaned.replace(">", "&gt;")
    cleaned = cleaned.replace('"', "&quot;")
    return cleaned

  @staticmethod
  def format_number(value:Optional[int]) -> str:
    if value is None:
      return "N/A"
    return f"{value:,}"

  @staticmethod
  def format_compact(value:int) -> str:
    if value >= 1_000_000:
      return f"{value / 1_000_000:.1f}M"
    if value >= 1_000:
      return f"{value / 1_000:.1f}K"
    return str(value)

  @staticmethod
  def format_timestamp(iso_value:Optional[str]) -> str:
    if not iso_value:
      return "Unknown"
    try:
      parsed = datetime.fromisoformat(iso_value)
      return parsed.strftime("%Y-%m-%d %H:%M:%S UTC")
    except ValueError:
      return iso_value

  @staticmethod
  def boost_badge(boost_level:int) -> str:
    icons = {3: "💎", 2: "⚡", 1: "✨", 0: "⬜"}
    return f"{icons.get(boost_level, '⬜')} Lv.{boost_level}"

  @staticmethod
  def rank_label(rank:int) -> str:
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    if rank in medals:
      return f"{medals[rank]} #{rank}"
    return f"#{rank}"

  @staticmethod
  def spotlight_label(rank:int) -> str:
    labels = {
      1: "🥇 1st Place",
      2: "🥈 2nd Place",
      3: "🥉 3rd Place",
    }
    return labels.get(rank, f"#{rank}")

  def render_header(self, snapshot_name:str, data:dict[str, Any]) -> list[str]:
    servers       = data.get("servers")                          or []
    total_done    = sum(server.get("giveaways_done",         0) for server in servers)
    total_active  = sum(server.get("active_giveaways_count", 0) for server in servers)
    total_members = sum(server.get("member_count")         or 0 for server in servers)
    total_boosts  = sum(server.get("server_boosts")        or 0 for server in servers)
    generated_at  = self.format_timestamp(data.get("generated_at_utc"))

    servers_badge = f"https://img.shields.io/badge/Servers-{len(servers)}-5865F2?style=for-the-badge&logo=discord&logoColor=white"
    active_badge  = f"https://img.shields.io/badge/Active_Giveaways-{total_active:,}-57F287?style=for-the-badge"
    done_badge    = f"https://img.shields.io/badge/Total_Done-{total_done:,}-FEE75C?style=for-the-badge"
    members_badge = f"https://img.shields.io/badge/Members-{self.format_compact(total_members)}-EB459E?style=for-the-badge"
    boosts_badge  = f"https://img.shields.io/badge/Server_Boosts-{total_boosts:,}-F47FFF?style=for-the-badge"

    return [
      '<div align="center">',
      "",
      "# 🎁 Discord Giveaways",
      "",
      "**Tracked Discord giveaway servers & boost tiers**",
      "",
      f"![Servers]({servers_badge}) ![Active]({active_badge}) ![Done]({done_badge}) ![Members]({members_badge}) ![Boosts]({boosts_badge})",
      "",
      f"`Snapshot: {snapshot_name}` • `Updated: {generated_at}`",
      "",
      "[🏆 Top 3 Servers](#-top-3-servers) • [📋 Leaderboard](#-server-leaderboard) • [🗂️ Server Directory](#-server-directory)",
      "",
      "</div>",
      "",
    ]

  def render_top_servers(self, servers:list[dict[str, Any]]) -> list[str]:
    top_servers = servers[:self.TOP_SPOTLIGHT_LIMIT]
    if not top_servers:
      return []

    lines = [f"## 🏆 Top {len(top_servers)} Servers", "", '<table width="100%">', "<tr>"]

    for rank, server in enumerate(top_servers, start = 1):
      name         = self.escape_html(server.get("name")) or "Unknown Server"
      icon_url     = server.get("icon_url")
      invite_url   = server.get("invite_url") or "#"
      members      = self.format_number(server.get("member_count"))
      boost_level  = server.get("boost_level")                               or 0
      boosts       = self.format_number(server.get("server_boosts")          or 0)
      active_count = self.format_number(server.get("active_giveaways_count") or 0)
      done_count   = self.format_number(server.get("giveaways_done")         or 0)

      icon_html = f'<img src="{icon_url}" width="72" height="72" /><br/>' if icon_url else ""

      cell_lines = [
        '<td align="center" width="33%" valign="top">',
        f"<h3>{self.spotlight_label(rank)}</h3>",
        f"{icon_html}<b>{name}</b><br/><br/>",
        f"🏆 <b>{done_count}</b> Done • 🎁 <b>{active_count}</b> Active<br/>",
        f"👥 {members} • {self.boost_badge(boost_level)} ({boosts})<br/><br/>",
        f'<a href="{invite_url}"><b>🚀 Join Server</b></a>',
        "</td>",
      ]
      lines.extend(cell_lines)

    lines.extend(["</tr>", "</table>", ""])
    return lines

  def render_leaderboard_table(self, servers:list[dict[str, Any]], start_rank:int = 1) -> list[str]:
    lines = [
      "| Rank | Server | Members | Online | Boosts | Active | Done | Invite |",
      "| :---: | :--- | ---: | ---: | :---: | ---: | ---: | :---: |",
    ]

    for offset, server in enumerate(servers):
      rank        = start_rank + offset
      name        = self.escape_markdown(server.get("name")) or "Unknown Server"
      icon_url    = server.get("icon_url")
      icon_html   = f'<img src="{icon_url}" width="18" height="18" align="absmiddle" /> ' if icon_url else ""
      members     = self.format_number(server.get("member_count"))
      online      = self.format_number(server.get("online_count"))
      boost_level = server.get("boost_level")                      or 0
      boosts      = self.format_number(server.get("server_boosts") or 0)
      active      = self.format_number(server.get("active_giveaways_count"))
      done        = self.format_number(server.get("giveaways_done"))
      invite_url  = server.get("invite_url") or ""
      invite_cell = f"[Join ↗]({invite_url})" if invite_url else "N/A"

      lines.append(f"| {self.rank_label(rank)} | {icon_html}**{name}** | {members} | {online} | {self.boost_badge(boost_level)} ({boosts}) | {active} | **{done}** | {invite_cell} |")

    lines.append("")
    return lines

  def render_leaderboard(self, servers:list[dict[str, Any]]) -> list[str]:
    visible_servers = servers[:self.VISIBLE_LIST_LIMIT]
    extra_servers   = servers[self.VISIBLE_LIST_LIMIT:]

    lines = ["## 📋 Server Leaderboard", ""]
    lines.extend(self.render_leaderboard_table(visible_servers, start_rank = 1))

    if extra_servers:
      start_rank = self.VISIBLE_LIST_LIMIT + 1
      end_rank   = len(servers)
      lines.append("<details>")
      lines.append(f"<summary>📋 Show {len(extra_servers)} More Servers (#{start_rank}–#{end_rank})</summary>")
      lines.append("")
      lines.extend(self.render_leaderboard_table(extra_servers, start_rank = start_rank))
      lines.append("</details>")
      lines.append("")

    return lines

  def render_server_card(self, rank:int, server:dict[str, Any]) -> list[str]:
    raw_name      = server.get("name") or "Unknown Server"
    html_name     = self.escape_html(raw_name)
    guild_id      = server.get("guild_id") or "Unknown"
    description   = self.escape_html(server.get("description"))
    icon_url      = server.get("icon_url")
    banner_url    = server.get("banner_url")
    invite_url    = server.get("invite_url")
    vanity_url    = server.get("vanity_url")
    all_invites   = server.get("all_invite_urls") or []
    members       = self.format_number(server.get("member_count"))
    online        = self.format_number(server.get("online_count"))
    boost_level   = server.get("boost_level")                               or 0
    boosts        = self.format_number(server.get("server_boosts")          or 0)
    active_count  = self.format_number(server.get("active_giveaways_count") or 0)
    done_count    = self.format_number(server.get("giveaways_done")         or 0)
    active_prizes = server.get("active_prizes")                             or []

    icon_cell = f'<img src="{icon_url}" width="64" height="64" />' if icon_url else "🎁"
    desc_html = f"<br/><i>{description}</i>" if description else ""

    invite_links = [f'<a href="{url}">{url.replace("https://", "")}</a>' for url in all_invites]
    if vanity_url and vanity_url not in all_invites:
      invite_links.insert(0, f'<a href="{vanity_url}">{vanity_url.replace("https://", "")}</a>')
    invite_display = " • ".join(invite_links) if invite_links else (f'<a href="{invite_url}">Join</a>' if invite_url else "N/A")

    asset_links = []
    if icon_url:
      asset_links.append(f'<a href="{icon_url}">Icon</a>')
    if banner_url:
      asset_links.append(f'<a href="{banner_url}">Banner</a>')
    assets_html = f" • 🎨 {' / '.join(asset_links)}" if asset_links else ""

    lines = [
      "<table>",
      "<tr>",
      f'<td width="84" align="center" valign="middle">{icon_cell}</td>',
      '<td valign="top">',
      f"<b>{self.rank_label(rank)} — {html_name}</b> <code>ID: {guild_id}</code>{desc_html}<br/><br/>",
      f"👥 <b>{members}</b> members (🟢 <b>{online}</b> online) • {self.boost_badge(boost_level)} (<b>{boosts}</b> boosts) • 🎁 <b>{active_count}</b> active / 🏆 <b>{done_count}</b> done<br/>",
      f"🔗 {invite_display}{assets_html}",
      "</td>",
      "</tr>",
      "</table>",
      "",
    ]

    if active_prizes:
      lines.append("<details>")
      lines.append(f"<summary>🎁 Active Giveaways ({len(active_prizes)})</summary>")
      lines.append("")
      for prize in active_prizes:
        lines.append(f"- {self.clean_text(prize)}")
      lines.append("")
      lines.append("</details>")
      lines.append("")

    lines.append("---")
    lines.append("")
    return lines

  def render_server_directory(self, servers:list[dict[str, Any]]) -> list[str]:
    visible_servers = servers[:self.VISIBLE_LIST_LIMIT]
    extra_servers   = servers[self.VISIBLE_LIST_LIMIT:]

    lines = ["## 🗂️ Server Directory", ""]
    for rank, server in enumerate(visible_servers, start = 1):
      lines.extend(self.render_server_card(rank, server))

    if extra_servers:
      start_rank = self.VISIBLE_LIST_LIMIT + 1
      end_rank   = len(servers)
      lines.append("<details>")
      lines.append(f"<summary>🗂️ Show {len(extra_servers)} More Servers (#{start_rank}–#{end_rank})</summary>")
      lines.append("")
      for offset, server in enumerate(extra_servers):
        lines.extend(self.render_server_card(start_rank + offset, server))
      lines.append("</details>")
      lines.append("")

    return lines

  def render_unresolved_invites(self, unresolved_invites:dict[str, str]) -> list[str]:
    if not unresolved_invites:
      return []

    lines = [
      "## ⚠️ Unresolved Invites",
      "",
      "<details>",
      f"<summary>Show {len(unresolved_invites)} invalid or expired invites</summary>",
      "",
      "| Invite URL | Reason |",
      "| :--- | :--- |",
    ]

    for code, reason in sorted(unresolved_invites.items()):
      lines.append(f"| `https://discord.gg/{code}` | `{reason}` |")

    lines.append("")
    lines.append("</details>")
    lines.append("")
    return lines

  def render(self, snapshot_name:str, data:dict[str, Any]) -> str:
    servers            = data.get("servers") or []
    unresolved_invites = data.get("unresolved_invites") or {}

    lines:list[str] = []
    lines.extend(self.render_header(snapshot_name, data))
    lines.extend(self.render_top_servers(servers))
    lines.extend(self.render_leaderboard(servers))
    lines.extend(self.render_server_directory(servers))
    lines.extend(self.render_unresolved_invites(unresolved_invites))
    return "\n".join(lines).rstrip() + "\n"

class GiveawayVisualizer:
  def __init__(self, snapshots_dir:Path = Path("./snapshots"), output_file:Path = Path("./README.md"), backlog_dir:Path = Path("./backlog")) -> None:
    self.loader      = SnapshotLoader(snapshots_dir)
    self.backup      = BackupManager(backlog_dir)
    self.formatter   = MarkdownFormatter()
    self.output_file = output_file

  def write_markdown(self, content:str) -> None:
    self.output_file.parent.mkdir(parents = True, exist_ok = True)
    with self.output_file.open("w", encoding = "utf-8") as file:
      file.write(content)

  def run(self, snapshot_path:Optional[Path] = None) -> Path:
    loaded_path, data = self.loader.load(snapshot_path)
    backup_path       = self.backup.backup_if_exists(self.output_file)

    if backup_path:
      print(f"[Backup] Saved previous {self.output_file} to {backup_path}")

    markdown = self.formatter.render(loaded_path.name, data)
    self.write_markdown(markdown)
    print(f"[Done] Wrote {len(data.get('servers') or [])} servers from {loaded_path.name} to {self.output_file}")
    return self.output_file

if __name__ == "__main__":
  GiveawayVisualizer().run()