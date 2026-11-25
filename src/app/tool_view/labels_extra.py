"""`labels.py` 之外的补充文案。

`labels.py` 由 `scripts/gen_tool_labels.py` 从 TS 文案生成，源里没有后加的引擎工具
（`delegate_task` / `session_search` / `skill_*` / 飞书与 yb 这批）。缺条目时
`tr()` 会把键名原样返回，界面标题就变成 `assistant.tool.titles.delegate_task.done`。
这里按下表补上，`i18n.py` 导入时并进 `LABELS`；重新生成 `labels.py` 不会冲掉它。

结构：name → (中文 done, pending, pendingAction, 英文 done, pending, pendingAction)
"""

from __future__ import annotations

from typing import Any

_ENTRIES: dict[str, tuple[str, str, str, str, str, str]] = {
    "annotate_preview": ("已标注预览", "正在标注预览", "正在标注", "Annotated preview", "Annotating preview", "Annotating"),
    "browser_back": ("已返回上一页", "正在返回上一页", "正在返回", "Went back a page", "Going back a page", "Going back"),
    "browser_console": ("已读控制台", "正在读控制台", "正在读取", "Read console output", "Reading console output", "Reading"),
    "browser_get_images": ("已获取页面图片", "正在获取页面图片", "正在获取", "Got page images", "Getting page images", "Getting"),
    "browser_press": ("已按键", "正在按键", "正在按键", "Pressed key", "Pressing key", "Pressing"),
    "browser_scroll": ("已滚动页面", "正在滚动页面", "正在滚动", "Scrolled page", "Scrolling page", "Scrolling"),
    "browser_vision": ("已查看页面截图", "正在查看页面截图", "正在查看", "Viewed page screenshot", "Viewing page screenshot", "Viewing"),
    "close_terminal": ("已关闭终端标签", "正在关闭终端标签", "正在关闭", "Closed terminal tab", "Closing terminal tab", "Closing"),
    "computer_use": ("已操作桌面", "正在操作桌面", "正在操作", "Used the desktop", "Using the desktop", "Using"),
    "cronjob_manage": ("已管理定时任务", "正在管理定时任务", "正在管理", "Managed cron job", "Managing cron job", "Managing"),
    "delegate_task": ("已派发子任务", "正在派发子任务", "正在派发", "Dispatched subagents", "Dispatching subagents", "Dispatching"),
    "desktop_preview": ("已操作预览窗", "正在操作预览窗", "正在操作", "Used the preview pane", "Using the preview pane", "Using"),
    "desktop_project": ("已切换项目", "正在切换项目", "正在切换", "Switched project", "Switching project", "Switching"),
    "discord": ("已操作 Discord", "正在操作 Discord", "正在操作", "Acted in Discord", "Acting in Discord", "Acting"),
    "discord_admin": ("已管理 Discord 服务器", "正在管理 Discord 服务器", "正在管理", "Managed Discord server", "Managing Discord server", "Managing"),
    "drive_preview": ("已浏览预览窗", "正在浏览预览窗", "正在浏览", "Browsed the preview pane", "Browsing the preview pane", "Browsing"),
    "feishu_doc_read": ("已读飞书文档", "正在读飞书文档", "正在读取", "Read Feishu doc", "Reading Feishu doc", "Reading"),
    "feishu_drive_add_comment": ("已添加飞书评论", "正在添加飞书评论", "正在添加", "Added Feishu comment", "Adding Feishu comment", "Adding"),
    "feishu_drive_list_comment_replies": ("已读评论回复", "正在读评论回复", "正在读取", "Read comment replies", "Reading comment replies", "Reading"),
    "feishu_drive_list_comments": ("已列出飞书评论", "正在列出飞书评论", "正在列出", "Listed Feishu comments", "Listing Feishu comments", "Listing"),
    "feishu_drive_reply_comment": ("已回复飞书评论", "正在回复飞书评论", "正在回复", "Replied to Feishu comment", "Replying to Feishu comment", "Replying"),
    "focus_pane": ("已切换面板", "正在切换面板", "正在切换", "Focused pane", "Focusing pane", "Focusing"),
    "gui_tour": ("已带你走一遍界面", "正在带你走一遍界面", "正在演示", "Started GUI tour", "Starting GUI tour", "Showing"),
    "kanban_attach": ("已附加文件", "正在附加文件", "正在附加", "Attached file", "Attaching file", "Attaching"),
    "kanban_attach_url": ("已附加链接文件", "正在附加链接文件", "正在附加", "Attached file from URL", "Attaching file from URL", "Attaching"),
    "kanban_attachments": ("已列出任务附件", "正在列出任务附件", "正在列出", "Listed task attachments", "Listing task attachments", "Listing"),
    "kanban_block": ("已阻塞任务", "正在阻塞任务", "正在阻塞", "Blocked task", "Blocking task", "Blocking"),
    "kanban_comment": ("已评论任务", "正在评论任务", "正在评论", "Commented on task", "Commenting on task", "Commenting"),
    "kanban_complete": ("已完成任务", "正在完成任务", "正在完成", "Completed task", "Completing task", "Completing"),
    "kanban_create": ("已创建任务", "正在创建任务", "正在创建", "Created task", "Creating task", "Creating"),
    "kanban_heartbeat": ("已上报心跳", "正在上报心跳", "正在上报", "Sent heartbeat", "Sending heartbeat", "Sending"),
    "kanban_link": ("已关联任务", "正在关联任务", "正在关联", "Linked tasks", "Linking tasks", "Linking"),
    "kanban_list": ("已列出任务", "正在列出任务", "正在列出", "Listed tasks", "Listing tasks", "Listing"),
    "kanban_request_changes": ("已请求修改", "正在请求修改", "正在请求", "Requested changes", "Requesting changes", "Requesting"),
    "kanban_request_review": ("已请求评审", "正在请求评审", "正在请求", "Requested review", "Requesting review", "Requesting"),
    "kanban_schedule": ("已安排任务", "正在安排任务", "正在安排", "Scheduled task", "Scheduling task", "Scheduling"),
    "kanban_show": ("已查看任务", "正在查看任务", "正在查看", "Showed task", "Showing task", "Showing"),
    "kanban_unblock": ("已解除阻塞", "正在解除阻塞", "正在解除", "Unblocked task", "Unblocking task", "Unblocking"),
    "manage_catalog": ("已管理插件", "正在管理插件", "正在管理", "Managed plugin catalog", "Managing plugin catalog", "Managing"),
    "manage_connections": ("已处理账号连接", "正在处理账号连接", "正在连接", "Connected account", "Connecting account", "Connecting"),
    "process_manage": ("已管理进程", "正在管理进程", "正在管理", "Managed process", "Managing process", "Managing"),
    "react_to_message": ("已回应消息", "正在回应消息", "正在回应", "Reacted to message", "Reacting to message", "Reacting"),
    "read_terminal": ("已读终端输出", "正在读终端输出", "正在读取", "Read terminal output", "Reading terminal output", "Reading"),
    "read_window_below": ("已查看后方窗口", "正在查看后方窗口", "正在查看", "Looked at window below", "Looking at window below", "Looking"),
    "session_search": ("已检索会话记录", "正在检索会话记录", "正在检索", "Searched past sessions", "Searching past sessions", "Searching"),
    "set_theme": ("已更换主题", "正在更换主题", "正在更换", "Changed theme", "Changing theme", "Changing"),
    "setup_beat": ("已设置节拍", "正在设置节拍", "正在设置", "Set up beat", "Setting up beat", "Setting up"),
    "show_tip": ("已显示提示", "正在显示提示", "正在提示", "Showed tip", "Showing tip", "Showing"),
    "skill_manage": ("已修改技能", "正在修改技能", "正在修改", "Edited skill", "Editing skill", "Editing"),
    "skill_view": ("已读技能", "正在读技能", "正在读取", "Read skill", "Reading skill", "Reading"),
    "skills_list": ("已列出技能", "正在列出技能", "正在列出", "Listed skills", "Listing skills", "Listing"),
    "text_to_speech": ("已生成语音", "正在生成语音", "正在生成", "Generated speech", "Generating speech", "Generating"),
    "todo_list": ("已更新任务清单", "正在更新任务清单", "正在更新", "Updated todo list", "Updating todo list", "Updating"),
    "video_analyze": ("已分析视频", "正在分析视频", "正在分析", "Analyzed video", "Analyzing video", "Analyzing"),
    "video_generate": ("已生成视频", "正在生成视频", "正在生成", "Generated video", "Generating video", "Generating"),
    "x_search": ("已搜索 X", "正在搜索 X", "正在搜索", "Searched X", "Searching X", "Searching"),
    "xai_video_edit": ("已编辑视频", "正在编辑视频", "正在编辑", "Edited video", "Editing video", "Editing"),
    "xai_video_extend": ("已延长视频", "正在延长视频", "正在延长", "Extended video", "Extending video", "Extending"),
    "yb_query_group_info": ("已查群信息", "正在查群信息", "正在查询", "Looked up group info", "Looking up group info", "Looking up"),
    "yb_query_group_members": ("已查群成员", "正在查群成员", "正在查询", "Looked up group members", "Looking up group members", "Looking up"),
    "yb_search_sticker": ("已找表情包", "正在找表情包", "正在查找", "Searched stickers", "Searching stickers", "Searching"),
    "yb_send_dm": ("已发私信", "正在发私信", "正在发送", "Sent direct message", "Sending direct message", "Sending"),
    "yb_send_sticker": ("已发表情包", "正在发表情包", "正在发送", "Sent sticker", "Sending sticker", "Sending"),
    "send_message": ("已发送消息", "正在发送消息", "正在发送", "Sent message", "Sending message", "Sending"),
    "mcp_filesystem_read_file": ("已读文件", "正在读文件", "正在读取", "Read file", "Reading file", "Reading"),
    "mcp_filesystem_read_text_file": ("已读取文本", "正在读取文本", "正在读取", "Read text file", "Reading text file", "Reading"),
    "mcp_filesystem_read_multiple_files": ("已批量读取文件", "正在批量读取文件", "正在批量读取", "Read multiple files", "Reading multiple files", "Reading"),
    "mcp_filesystem_list_directory": ("已列出目录", "正在列出目录", "正在列出", "Listed directory", "Listing directory", "Listing"),
    "mcp_filesystem_list_directory_with_sizes": ("已列出目录及大小", "正在列出目录及大小", "正在列出", "Listed directory with sizes", "Listing directory with sizes", "Listing"),
    "mcp_filesystem_directory_tree": ("已生成目录树", "正在生成目录树", "正在生成", "Generated directory tree", "Generating directory tree", "Generating"),
    "mcp_filesystem_get_file_info": ("已查看文件信息", "正在查看文件信息", "正在查看", "Looked up file info", "Looking up file info", "Looking up"),
    "mcp_filesystem_search_files": ("已搜索文件", "正在搜索文件", "正在搜索", "Searched files", "Searching files", "Searching"),
}

def _flatten_entries() -> dict[str, dict[str, str]]:
    """拍平成 `i18n.tr()` 用的点号键，跟 `labels.LABELS` 的形态保持一致。"""
    extra: dict[str, dict[str, str]] = {"zh": {}, "en": {}}
    for name, (zh_done, zh_pending, zh_action, en_done, en_pending, en_action) in _ENTRIES.items():
        base = f"assistant.tool.titles.{name}"
        extra["zh"].update(
            {f"{base}.done": zh_done, f"{base}.pending": zh_pending, f"{base}.pendingAction": zh_action}
        )
        extra["en"].update(
            {f"{base}.done": en_done, f"{base}.pending": en_pending, f"{base}.pendingAction": en_action}
        )
    return extra


EXTRA: dict[str, dict[str, Any]] = _flatten_entries()

_COUNTS_ZH: dict[str, Any] = {
    "result": lambda count: f"{count} 条结果",
    "match": lambda count: f"{count} 条匹配",
    "file": lambda count: f"{count} 个文件",
    "item": lambda count: f"{count} 项",
    "task": lambda count: f"{count} 个任务",
    "search": lambda count: f"{count} 次搜索",
    "source": lambda count: f"{count} 个来源",
    "document": lambda count: f"{count} 个文档",
    "row": lambda count: f"{count} 行",
    "step": lambda count: f"{count} 个步骤",
    "todo": lambda count: f"{count} 个待办",
    "entry": lambda count: f"{count} 条记录",
    "field": lambda count: f"{count} 个字段",
    "job": lambda count: f"{count} 个任务",
    "command": lambda count: f"{count} 条命令",
    "button": lambda count: f"{count} 个按钮",
    "link": lambda count: f"{count} 个链接",
    "input": lambda count: f"{count} 个输入框",
    "other": lambda count, text: f"{count} 项",
}

_COUNTS_EN: dict[str, Any] = {
    "result": lambda count: f"{count} result{'' if count == 1 else 's'}",
    "match": lambda count: f"{count} match{'' if count == 1 else 'es'}",
    "file": lambda count: f"{count} file{'' if count == 1 else 's'}",
    "item": lambda count: f"{count} item{'' if count == 1 else 's'}",
    "task": lambda count: f"{count} task{'' if count == 1 else 's'}",
    "search": lambda count: f"{count} search{'' if count == 1 else 'es'}",
    "source": lambda count: f"{count} source{'' if count == 1 else 's'}",
    "document": lambda count: f"{count} document{'' if count == 1 else 's'}",
    "row": lambda count: f"{count} row{'' if count == 1 else 's'}",
    "step": lambda count: f"{count} step{'' if count == 1 else 's'}",
    "todo": lambda count: f"{count} todo{'' if count == 1 else 's'}",
    "entry": lambda count: f"{count} entr{'y' if count == 1 else 'ies'}",
    "field": lambda count: f"{count} field{'' if count == 1 else 's'}",
    "job": lambda count: f"{count} job{'' if count == 1 else 's'}",
    "command": lambda count: f"{count} command{'' if count == 1 else 's'}",
    "button": lambda count: f"{count} button{'' if count == 1 else 's'}",
    "link": lambda count: f"{count} link{'' if count == 1 else 's'}",
    "input": lambda count: f"{count} input{'' if count == 1 else 's'}",
    "other": lambda count, text: text,
}

EXTRA["zh"].update({f"assistant.tool.counts.{noun}": fn for noun, fn in _COUNTS_ZH.items()})
EXTRA["en"].update({f"assistant.tool.counts.{noun}": fn for noun, fn in _COUNTS_EN.items()})

EXTRA["zh"].update(
    {
        "assistant.tool.details.matchCount": lambda path, count: f"{path}  {count} 处",
        "assistant.tool.details.totalCount": lambda total: f"…共 {total} 条",
        "assistant.tool.details.truncatedMark": "（已截断）",
        "assistant.tool.details.outputTruncated": "输出已截断（超出 64KB）",
        "assistant.tool.status.stopped": "已停止",
        "assistant.tool.status.unfinished": "没跑完",
        "assistant.tool.details.noMatches": "没有匹配文件",
        "assistant.tool.details.label": "详情",
        "assistant.tool.details.snapshotLabel": "快照摘要",
        "assistant.tool.details.errorLabel": "错误详情",
        "assistant.tool.details.topControls": lambda names: f"主要控件：{names}",
        "assistant.tool.details.moreItems": lambda count: f"- … 还有 {count} 项",
        "assistant.tool.details.moreFields": lambda count: f"- … 还有 {count} 个字段",
        "assistant.tool.details.extraCommands": lambda count: f"{count} 条命令",
        "assistant.tool.details.duration": lambda value: f"耗时：{value}",
        "assistant.tool.details.durationKey": "耗时：",
        "assistant.tool.details.noResultsCount": "0 条结果",
        "assistant.tool.details.noResults": "没有找到结果",
        "assistant.tool.details.emptyFile": "（空文件）",
        "assistant.tool.errors.commandExitCode": lambda code: f"命令失败（退出码 {code}）",
        "assistant.tool.errors.generic": "工具返回了错误",
        "assistant.tool.errors.successFalse": "工具执行失败。",
        "assistant.tool.errors.statusFailed": lambda status: f"工具返回状态「{status}」。",
        "assistant.tool.cron.emptySubtitle": "没有定时任务",
        "assistant.tool.cron.jobCount": lambda count: f"{count} 个定时任务",
        "assistant.tool.cron.jobNameFallback": "未命名任务",
        "assistant.tool.cron.actionLabel": lambda action, name: f"{action} {name}",
        "assistant.tool.cron.actionOnly": lambda action: f"定时任务 {action}",
        "assistant.tool.cron.emptyDetail": "还没有安排定时任务",
        "assistant.tool.cron.field.schedule": "执行计划",
        "assistant.tool.cron.field.repeat": "重复",
        "assistant.tool.cron.field.delivery": "投递方式",
        "assistant.tool.cron.field.nextRun": "下次运行",
        "assistant.tool.subtitle.navigatedInBrowser": "已在浏览器中打开",
        "assistant.tool.subtitle.capturedSnapshot": "已捕获浏览器可访问性快照",
        "assistant.tool.subtitle.clickedOnPage": "已点击页面元素",
        "assistant.tool.subtitle.clickedRef": lambda ref: f"已点击页面元素（内部引用 {ref}）",
        "assistant.tool.subtitle.clicked": lambda target: f"已点击 {target}",
        "assistant.tool.subtitle.filledInput": "已填写页面输入",
        "assistant.tool.subtitle.fieldLabel": lambda field: f"字段：{field}",
        "assistant.tool.subtitle.valueLabel": lambda value: f"值：{value}",
        "assistant.tool.subtitle.query": lambda query: f"查询：{query}",
        "assistant.tool.subtitle.queriedWeb": "已查询网页来源",
        "assistant.tool.subtitle.executedCommand": "已执行命令",
        "assistant.tool.subtitle.changedFile": "已修改文件",
        "assistant.tool.subtitle.fetchedWebpage": "已抓取网页",
    }
)
EXTRA["en"].update(
    {
        "assistant.tool.details.matchCount": lambda path, count: f"{path}  {count} matches",
        "assistant.tool.details.totalCount": lambda total: f"…{total} in total",
        "assistant.tool.details.truncatedMark": " (truncated)",
        "assistant.tool.details.outputTruncated": "Output truncated (over 64KB).",
        "assistant.tool.status.stopped": "stopped",
        "assistant.tool.status.unfinished": "not finished",
        "assistant.tool.details.noMatches": "No matching files",
        "assistant.tool.details.label": "Details",
        "assistant.tool.details.snapshotLabel": "Snapshot summary",
        "assistant.tool.details.errorLabel": "Error details",
        "assistant.tool.details.topControls": lambda names: f"Top controls: {names}",
        "assistant.tool.details.moreItems": lambda count: f"- … {count} more item{'' if count == 1 else 's'}",
        "assistant.tool.details.moreFields": lambda count: f"- … {count} more field{'' if count == 1 else 's'}",
        "assistant.tool.details.extraCommands": lambda count: f"{count} command{'' if count == 1 else 's'}",
        "assistant.tool.details.duration": lambda value: f"Duration: {value}",
        "assistant.tool.details.durationKey": "Duration:",
        "assistant.tool.details.noResultsCount": "0 results",
        "assistant.tool.details.noResults": "No results found",
        "assistant.tool.details.emptyFile": "(empty file)",
        "assistant.tool.errors.commandExitCode": lambda code: f"Command failed with exit code {code}.",
        "assistant.tool.errors.generic": "Tool returned an error.",
        "assistant.tool.errors.successFalse": "Tool returned success=false.",
        "assistant.tool.errors.statusFailed": lambda status: f'Tool returned status "{status}".',
        "assistant.tool.cron.emptySubtitle": "No cron jobs",
        "assistant.tool.cron.jobCount": lambda count: f"{count} cron job{'' if count == 1 else 's'}",
        "assistant.tool.cron.jobNameFallback": "job",
        "assistant.tool.cron.actionLabel": lambda action, name: f"{action} {name}",
        "assistant.tool.cron.actionOnly": lambda action: f"Cron {action}",
        "assistant.tool.cron.emptyDetail": "No cron jobs scheduled",
        "assistant.tool.cron.field.schedule": "Schedule",
        "assistant.tool.cron.field.repeat": "Repeat",
        "assistant.tool.cron.field.delivery": "Delivery",
        "assistant.tool.cron.field.nextRun": "Next run",
        "assistant.tool.subtitle.navigatedInBrowser": "Navigated in browser",
        "assistant.tool.subtitle.capturedSnapshot": "Captured a browser accessibility snapshot",
        "assistant.tool.subtitle.clickedOnPage": "Clicked on page",
        "assistant.tool.subtitle.clickedRef": lambda ref: f"Clicked page element (internal ref {ref})",
        "assistant.tool.subtitle.clicked": lambda target: f"Clicked {target}",
        "assistant.tool.subtitle.filledInput": "Filled page input",
        "assistant.tool.subtitle.fieldLabel": lambda field: f"Field: {field}",
        "assistant.tool.subtitle.valueLabel": lambda value: f"Value: {value}",
        "assistant.tool.subtitle.query": lambda query: f"Query: {query}",
        "assistant.tool.subtitle.queriedWeb": "Queried web sources",
        "assistant.tool.subtitle.executedCommand": "Executed command",
        "assistant.tool.subtitle.changedFile": "Changed file",
        "assistant.tool.subtitle.fetchedWebpage": "Fetched webpage",
    }
)
