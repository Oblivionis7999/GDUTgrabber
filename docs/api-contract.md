# GDUTgrabber JS 桥 API 契约（前后端共同遵守）

pywebview 的 `js_api` 对象暴露以下方法。每个方法返回 Promise，结果统一是信封：

```json
{ "ok": true, "data": ... }
```

或

```json
{ "ok": false, "error": { "code": "password_required", "message": "需要输入密码", "hint": "..." } }
```

前端不要依赖抛异常；统一检查 `result.ok`。错误要同时展示 `message` 和 `hint`（toast 或页内提示）。
前端在 `pywebviewready` 事件之后调用 API（如果 `window.pywebview.api` 已存在则直接调用）。没有 mock 模式。

## 方法

### `bootstrap()`

```ts
{
  version: string;                 // "0.1.0"
  platform: "win32" | "darwin" | "linux";
  accounts: { username: string; has_password: boolean }[];
  last_username: string | null;
  selected_courses: Record<string, Course[]>;   // 每个账号的抢课清单
  tasks: Task[];
  guide_enabled: boolean;
  keyring: { available: boolean; backend: string };
}
```

### 账号

- `add_account(username: string, password: string, remember: boolean) -> { username: string; persisted: boolean }`
  - 添加/更新账号；后端会实际登录一次并拉取课程验证；失败不改动已保存凭据。
  - `persisted=false` 表示密码只保留在本次运行内存（系统保险箱不可用或用户没勾记住）。
- `remove_account(username: string) -> null`：同时停止并删除该账号任务、清掉清单和凭据。前端需先确认。
- `set_last_account(username: string) -> null`

账号缺密码时，任何需要登录的操作会返回错误码 `password_required`。前端打开密码弹窗，让用户输入密码并调用
`add_account(username, password, remember)`，成功后重试原操作。

### 课程

- `search_courses(username: string, keyword: string, page: number, size: number) -> Course[]`
  - 按课程名称搜索；`keyword` 可为空；`page` 从 1 开始。返回数量小于 `size` 时没有更多。
- `get_lessons(username: string, course_id: number) -> Lesson[]`：课程节次详情。
- `save_selected(username: string, courses: Course[]) -> Course[]`：整表保存抢课清单，后端去重并返回保存结果。

### 任务

- `create_task(username: string, start_at_iso: string, priority_mode: boolean, retry: boolean, delay: number) -> Task`
  - 用当前账号已保存的抢课清单创建任务，并**立即启动（等待或立即执行）**。
  - `start_at_iso` 是带时区 ISO 字符串（前端用 `date.toISOString()`）；开始时间必须在未来。
  - `delay` 秒，后端最小 0.5。
- `list_tasks() -> Task[]`：全部账号的任务，活动任务在前。
- `start_task(task_id: string) -> Task`：启动/重试/已过期任务的“立即开始”。
- `stop_task(task_id: string) -> Task`
- `delete_task(task_id: string) -> null`：活动任务会先停止。

### 其他

- `set_guide_enabled(enabled: boolean) -> boolean`
- `open_log_dir() -> string`：用系统文件管理器打开日志目录。
- `open_url(url: string) -> null`：只允许已知的 GitHub / GNU 许可证链接。

## 数据结构

```ts
type Course = {
  id: number;
  name: string;
  teacher: string;
  category: string;
  chosen: number;
  limit: number;
  source: number; // 0=EAS
  note: string;
};

type Lesson = {
  name: string;
  term: string;
  week: number;
  day: number | null;            // 1=周一 ... 7=周日，未知为 null
  content_type: string;
  location_type: string;
  location: string;
  teachers: string[];
  sessions: number[];            // 节次，如 [6, 7]
};

type TaskConfig = {
  start_at: string;              // ISO UTC
  delay_seconds: number;         // 0.5
  retry: boolean;
  priority_mode: boolean;
};

type TaskOutcome = {
  course_id: number;
  label: string;                 // 例如 "体育(2) · 沈苗"
  result: "selected" | "skipped";
  reason: string;                // selected 为空或 "已选过"；skipped 是 "已满员" 等
};

type Task = {
  id: string;
  username: string;
  courses: Course[];
  config: TaskConfig;
  created_at: string;            // ISO UTC
  armed: boolean;                // 是否已启动（等待/进行中或等待恢复）
  status: "idle" | "waiting" | "running" | "done" | "failed" | "expired";
  message: string;               // 人话进度/结果
  outcomes: TaskOutcome[];
  pending: number[];             // 尚未结束的课程 id
};
```

任务状态中文映射建议：
- `idle`：未开始
- `waiting`：等待开始
- `running`：正在进行
- `done`：已完成
- `failed`：已停止（失败）
- `expired`：已过期
- 按钮：等待/进行中 → “停止”；`idle` 且开始时间在未来 → “启动”；`idle`/`failed`/`expired`/`done` 且开始时间已过 → “立即开始”；`done` 且未来 → “再次启动”（一般少见）。

## 错误码（前端重点处理）

- `password_required`：打开密码弹窗 → `add_account` → 重试原操作。
- `invalid_credentials` / `login_failed` / `verify_needed` / `authorization_failed`：展示 message + hint。
- `network_error` / `proxy_error`：展示 message + hint，提供“重试”按钮。
- `start_time_past`：提示重新选一个未来时间。
- `no_courses`：提示先在第 2 步加入课程。
- `task_active` / `task_not_found`：一般通过刷新列表即可恢复。
- `unexpected`：展示通用错误 + hint（提示可到“关于”里打开日志目录）。

## 界面流程约定（前端）

- 顶部品牌 `GDUTgrabber` + “广工选课小助手”；右上角“隐藏引导/显示引导”和“关于”。
- 4 步步骤条：登录账号 → 选择课程 → 设置时间 → 开始抢课。步骤条永远可点击，但 2/3 步缺前置条件时给 toast 提示并留在当前步骤。
- 引导关闭时隐藏 `.guide-only` 类元素，步骤条仍保留；状态存后端 `set_guide_enabled`。
- 首次进入按以下规则选起始步骤：无账号→1；有账号但当前没有已选课程→2（若该账号有密码则自动加载第一页）；已有清单且有任务→4；已有清单无任务→3。
- 第 1 步：账号卡片（单击切换）、添加账号折叠表单（默认无账号时展开）、`has_password=false` 时显示内联“输入密码登录”表单；不记住密码/保险箱不可用要有清楚说明。
- 第 2 步：搜索框（仅按课程名称）、结果表（课程/教师/类别/人数/操作）、加载更多、详情弹窗、右侧/下方“我的抢课清单”带序号、上移/下移/移除。
- 第 3 步：`datetime-local`（`step=1`，默认 now+5min）、本地人话预览与倒计时（过去时间要红色提示）、折叠的高级设置（优先顺位默认开、失败自动重试默认开、每轮间隔默认 0.5 秒最小 0.5）。
- 第 4 步：确认摘要（账号、时间、课程顺序、策略）+ 主按钮“确认并开始抢课”+ 我的任务列表。若已存在相同配置的等待/进行中任务，禁用主按钮并说明。创建成功后 toast 并刷新任务。
- 任务列表每 ~1.5 秒通过 `list_tasks` 刷新（只在页面可见时），默认按后端顺序显示；状态变化时更新，不要打扰用户输入（不要整页重绘）。
- 删除任务、移除账号要自定义确认弹窗；支持 Esc 关闭弹窗；点击遮罩关闭非表单弹窗（确认框点遮罩视为取消）。
- 无外部 CDN、无外部字体/图标库；全部系统字体 + 内联 SVG。资源只用相对路径（`styles.css`、`app.js`）。
