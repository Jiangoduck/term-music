# uTools Markdown 笔记与「AI 创建」文件夹

记录当时「TMPlayer Windows 构建与交接说明」这份 uTools Markdown 笔记是怎么创建的。

## 1. 当时的创建方式

通过 uTools 的 Markdown 笔记 MCP 工具创建，而不是 shell 命令或手写文件：

- 工具：`notes_markdown_notes_create`（MCP 侧完整名为 `utools_notes_markdown_notes_create`）
- 参数：
  - `title`：`TMPlayer Windows 构建与交接说明`
  - `content`：交接说明的 Markdown 正文
- 返回：
  ```json
  {"success": true, "message": "笔记创建成功，已存入目录「AI 创建」"}
  ```

也就是说：

- **没有**执行 `mkdir` 去建文件夹；
- **「AI 创建」文件夹是 uTools 笔记插件/MCP 集成自动创建并归入的**；
- 当前 MCP 工具集只有 `create / search / get / render`，**没有「新建文件夹」接口**；后续通过同一工具创建的笔记默认也会进「AI 创建」。

## 2. 手动建文件夹

uTools 里：

1. 打开 **Markdown 笔记**
2. 左侧栏点 **新建文件夹**（或右键新建）
3. 把已有笔记拖进去

这是 uTools 自己管理的笔记目录，不是文件系统里的普通目录，不要用 `mkdir` 去它的存储里硬建。

## 3. 和桌面 `交接说明.md` 的关系

- 桌面（Windows 包）里的 `交接说明.md` 是**文件系统里的独立文件**，通过写文件 / `cp` 生成；
- uTools 笔记和这份文件是**两份独立副本**；
- 改了其中一份，**不会自动同步**到另一份；需要的话手动覆盖，或重新用 MCP 创建一次。

## 4. 如果要做自动化

- 新建/移动文件夹：当前 MCP 工具没有这个能力，需要在 uTools 笔记 UI 操作；
- 创建/更新笔记：可以用 `notes_markdown_notes_create`；更新已有笔记没有直接工具，通常做法是新建一条同名/新版本笔记，或在上层工具支持更新接口后再接入。
