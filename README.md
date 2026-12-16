<div align="center">

# 课工坊 · LessonCraft

**面向一线教师的开源 AI 教学工作台与校园教务一体化平台**

从一份教材出发，完成教案、图文课件与随堂练习，在同一个工作台跟进学生表现和教务审批。

[![License MIT](https://img.shields.io/badge/License-MIT-2563eb)](./LICENSE)
![Vue 3](https://img.shields.io/badge/Vue-3-42b883?logo=vuedotjs&logoColor=white)
![Spring Boot 3.5](https://img.shields.io/badge/Spring_Boot-3.5-6db33f?logo=springboot&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![MySQL 8.4](https://img.shields.io/badge/MySQL-8.4-4479a1?logo=mysql&logoColor=white)
![Redis 7.4](https://img.shields.io/badge/Redis-7.4-dc382d?logo=redis&logoColor=white)

[核心功能](#核心功能) · [界面预览](#界面预览) · [功能支持](#功能支持与运行说明) · [系统架构](#系统架构) · [快速开始](#快速开始) · [常见问题](#常见问题) · [Roadmap](#roadmap)

<img src="./docs/assets/ppt-poetry-showcase.jpg" width="100%" alt="《记承天寺夜游》课件成片，左侧品读月色，右侧为水墨月夜庭院">

*《记承天寺夜游》课堂课件 · AI 将月夜庭院绘成水墨插图，与“虚实相生”的品读要点并排呈现。*

</div>

## 适用场景

教师常常需要把同一段教材反复整理成教案、投影片和练习题，课后又要切换系统查成绩、核对学生档案、跟进申请。课工坊支持学校自部署，让教师在备课时复用原文，在办理教务时沿用已有的岗位与任课权限。

以一节古文课为例，先从学校共享资料中找出写景段落，要求智能对话给出板书和探究问题。把教学目标与活动整理成教案后，点击「继续制作课件」，在品读页调整插图，再围绕同一考点编一组随堂练习。课后可查阅所教班级的成绩，发现录入有误时直接发起更正申请。

## 核心功能

### 智能教学工作台

| 入口 | 教师可以完成的工作 |
| --- | --- |
| **PPT 生成** | 导入图文资料或接续教案，通过对话拟定逐页大纲，选主题并生成课件。预览时可修改当前页、重绘整套课件、重试页内配图，保存草稿并导出可编辑的 PPTX。 |
| **智能对话与资料库** | 流式生成讲解、板书和探究问题。按文件检索个人资料或学校已发布资料，回看文件名、页码或段落。管理员可替换、下架和重新发布共享资料。 |
| **教案设计** | 围绕教学目标、重难点和课堂活动起草教案。按章节查看并采用修订建议，也可直接编辑全文，保存历史稿或导出 Word。 |
| **AI 出题** | 按题型、题量与难度组卷，预览后逐题换题、编辑或生成变式。例如保留原图、改变数值，分别导出学生版 Word 试卷与教师版答案。 |
| **作文评阅** | 自编或生成评分量表，粘贴作文或识别照片。教师校对原文、核查分项依据、调整得分和反馈，确认后导出 Word。 |
| **微课制作** | 从课件工作台点击「继续制作微课」，逐页编辑讲稿、试听中文配音，合成 MP4。 |

### 校园教务管理系统

| 业务 | 主要流程 |
| --- | --- |
| **学生与班级** | 按年级、班级筛选学生，查看档案和关联记录。学生、成绩、课表和体测支持下载 Excel 模板、检查错误行后确认导入。 |
| **考试与成绩** | 配置考试、科目与满分，登记分数或缺考，查看成绩明细、汇总排名并发布。补考与重修单独登记、排期和录入结果，保留原考排名。 |
| **课表与审批** | 按班级或教师查看指定周课表，支持单双周。教师申请换课或更正已发布成绩，审核人核对后通过或驳回，换课审批时复查冲突。 |
| **学生发展** | 记录奖惩、日常行为与体测成绩，按学期或毕业年份归档体测数据，生成、修改并保存学生评语。 |
| **账号与权限** | 管理员配置岗位、带班和任课关系。任课教师按班级与科目授权，班主任查看所带班全科，级长按年级查看，校长和副校长可查看全校。 |

### 重点功能详解

#### 1. AI 课件制作与教学配图（PPT Studio）

输入课题、接续教案或导入图文 → 对话拟定并修改大纲 → 选择模板与主题 → 逐页生成与精修 → 导出 PPTX 或继续制作微课

- **先定内容，再选风格**。逐页核对标题和教学要点，再选择「现代课堂」「水墨国风」「学术极简」等主题。课件在后台异步生成，界面按构思、配图、逐页绘制和整理展示进度。
- **直接在画布上改课件**。在 SVG 预览中点击文字即可修改，也可调整页序、插入新页或撤销上一步。需要统一风格时，可通过对话修改整套课件，也可只调整当前页。
- **围绕教学内容配图**。在「本页配图」中选择图片位置，描述要呈现的场景，或上传本地图片。某一页效果不理想时，可单独重绘该页或重试其中一张配图。
- **保留可编辑的教学素材**。导出时将支持的 SVG 文字和图形转换为 PowerPoint 原生文本框和形状，方便课前再改。调整好逐页讲稿后，可点击「继续制作微课」。

#### 2. 教案设计与资料引用

选取教材 → 起草结构化教案 → 分章节修订 → 保存或导出 Word → 制作课件或生成随堂练习

- **从教材原文起草**。导入教材，或从个人和学校共享资料库选取参考资料。围绕教学目标、重难点和课堂活动组织教案，引用处标明资料来源。
- **只改需要调整的环节**。点击「改这一步」，提出“增加一次同桌讨论”或“把导入缩短到两分钟”等要求。先预览建议，采纳后只替换所选内容，也可直接编辑全文。
- **让一份教案接着用**。从「历史草稿」重开已保存的教案，定稿后导出 Word。点击「制作课件」或「出随堂题」，即可把课题、年级和教案正文带入下一步。

#### 3. AI 智能出卷与变式组卷

设置考点与题型、提供材料或上传原卷 → 生成试卷 → 逐题编辑、换题或出变式 → 导出学生卷与教师稿

- **按教学目的组卷**。可按知识点设置题型、题量、分值与难度，也可基于讲义出题，或上传 DOCX 参考卷，解析原卷结构后仿出新卷。
- **让变式考查同一个知识点**。逐题编辑或更换候选题，也可用「AI 变式」指定保留项。以几何题为例，要求保留考点和图示结构，只改变已知条件与数值，再核对新题、答案和推导过程。
- **分别准备练习与讲评材料**。网页用 KaTeX 预览 LaTeX 公式和题目排版。导出 Word 时保留公式与配图，学生卷用于作答，教师稿提供答案与解析，并可选择附上原题干。

#### 4. 对话式教务 Agent 与教学资料库

自然语言提问 → 检索教学原文或调用教务工具 → 补充必要条件 → 查看结果或确认写入 → 跟进审批

- **备课时可核对出处**。对话支持流式回答、深度思考、联网搜索及 Word（DOCX）、PDF、图片等附件。选用个人或学校共享资料库时，本轮关闭联网搜索，可按文件名、页码或段落回查原文。
- **按问题自动选择工具**。Agent 可查询成绩、考试排名、学生档案、课表和体测记录，也可生成学情报告。遇到同名学生或多场考试时，先追问学号、班级或学期，教师可在原对话中补充。
- **查询和写入都受权限约束**。Java 后端根据登录账号的岗位、所带班级和任课科目校验请求。对话中新增或修改学生档案、申请换课或更正成绩时，先展示预览卡片，教师确认后再复核权限与记录。
- **区分确认提交与审批通过**。档案变更通过复核后保存。换课和成绩更正申请经教师确认后写入待审核队列，审批通过后才更新课表或成绩。

#### 5. 作文评阅与微课制作

**作文评阅**　制定量表 → 核查原文 → 导出定稿　｜　**微课制作**　导入课件 → 试听旁白 → 合成 MP4

- **按量表评阅作文**。教师可自定义评分量表或让 AI 按题目生成。粘贴作文或上传照片识别文字后，先校对原文，再进行分项评阅。
- **由教师核定得分与反馈**。逐项对照原文摘录与评分依据，修正分数、编辑反馈，确认并保存定稿后导出 Word。
- **逐页打磨微课讲稿**。从课件工作台接续制作或导入 PPTX，逐页编辑讲稿并试听中文配音。合成视频需要 Windows 桌面版 PowerPoint 和中文语音引擎。

## 界面预览

### 动态演示：对话式教务工具调用与审批闭环

![教师在智能对话中查成绩、查课表，确认换课预览后，在教务审批页查看新增的待审核申请](./docs/assets/chat-tools-demo.gif)

[观看高清 MP4 原片（1280 × 720，0.47 MB）](./docs/assets/chat-tools-demo.mp4) · 查成绩 → 查课表 → 预览并确认换课申请 → 在教务端查看待审核记录

本次录屏全部使用虚构演示数据。教师用自然语言查询林知远的成绩（语文 88 分、数学 92 分），再查看六年级 1 班第 5 周课表，分别调用 `query_student_scores` 和 `query_timetable`。

提出换课请求后，`prepare_schedule_swap` 先展示「换课申请 · 待确认」预览卡片。**教师点击「确认」后，系统才将申请写入数据库。** 切换到教务「换课申请」页，即可在待审核队列中看到刚提交的第 8 周申请。

### 从备课到随堂练习

| PPT 课件工作台 | 智能对话与资料库 |
| :---: | :---: |
| ![课件对话与逐页大纲](./docs/assets/slides-studio.png) | ![智能对话生成板书与探究问题](./docs/assets/workbench-chat.png) |
| 对话生成大纲，选择主题后逐页制作课件。 | 结合资料库提问，流式查看板书设计和探究问题。 |
| **教案设计** | **AI 智能出卷** |
| ![教案正文与章节修订入口](./docs/assets/lesson-design.png) | ![随堂练习试卷预览](./docs/assets/quiz-workbench.png) |
| 核对教学目标与重难点，按章节修订后导出教案。 | 配置题型，逐题生成变式，在试卷预览中核对随堂练习。 |

### 从日常记录到教务审批

| 教务首页 | 教务审批 |
| :---: | :---: |
| ![教务首页统计与常用入口](./docs/assets/academic-home.png) | ![换课申请列表及通过与驳回操作](./docs/assets/academic-approvals.png) |
| 汇总学生、成绩、排课与待审核数量，直达常用页面。 | 图中为换课待办，换课与成绩更正均可在对应页面通过或驳回。 |
| **学生档案** | **成绩管理** |
| ![按班级查询学生档案](./docs/assets/academic-students.png) | ![期中与期末各科成绩明细](./docs/assets/academic-grades.png) |
| 按年级和班级筛选，查看学生档案与班级记录。 | 核对期中、期末成绩明细，查看汇总排名并发布成绩。 |

## 功能支持与运行说明

### ✅ 已完整支持

| 模块 | 功能与使用说明 |
| --- | --- |
| **智能教学工作台** | 支持 AI 对话与资料库问答、教案设计与章节修订、AI 课件生成与页内教学配图、智能出题与变式组卷、作文评阅。在 `.env` 中配置大模型和生图 API 即可使用在线生成。未配置密钥时，也可体验离线样例和本地导出。 |
| **校园教务与权限审批** | 支持学生档案管理、考试配置与成绩发布、排课、换课与成绩更正审批、补考重修和学生发展记录。按角色、班级和科目控制访问权限，常规教务无需模型密钥。 |
| **文档解析与导出** | 支持常见图文资料解析，图片与扫描件可按需启用视觉模型或本地 Tesseract OCR。教案和试卷可导出为 Word，课件可导出为可编辑的 PPTX。提供[语文与数学题库导入脚本](./scripts/import_quiz_bank.py)及[数学专用脚本](./scripts/import_math_bank.py)，仓库不内置第三方商用题库。 |

### ⚙️ 平台与环境要求

- **微课 MP4 合成**需要 Windows 本机安装桌面版 PowerPoint 和中文语音引擎。素材与成片保存在 `.runtime/media`。
- **当前部署形态**支持在 Windows 上通过 [`run.ps1`](./run.ps1) 一键启停应用。MySQL 与 Redis 可由 Docker Compose 管理，也可直接连接已有实例。

> **数据说明**　演示数据均为虚构数据。外部模型服务商可能接收提示词、资料片段或图片。使用真实教学材料前，请遵循学校的数据使用要求并对学生信息脱敏。

### Roadmap

- [ ] 提供全栈 Docker Compose 部署方案。
- [ ] 提供 Linux 与 macOS 启停脚本。

## 系统架构

```mermaid
flowchart TD
    Web["Vue 3 · 教学工作台与校园教务"] -->|/api| Java["Spring Boot · 身份、权限与审批"]
    Java --> DB[("MySQL · 教务记录、会话与草稿")]
    Java --> Cache[("Redis · 登录会话")]
    Java -->|生成、解析与导出| AI["FastAPI · 教学服务与 Agent"]
    AI -->|教务工具回调| Java
    AI --> LLM["外部语言模型与生图服务"]
    AI --> Files["文档导出 · DOCX / PPTX"]
    AI --> Video["Windows PowerPoint 与中文语音 · MP4"]
```

**AI 负责理解意图和生成教学内容，Java 负责判断当前账号能查什么、能改什么，并执行审批与落库。** 以对话中的成绩更正为例：

1. **限定查询范围**。Agent 识别查分意图，调用 Java 教务工具。Java 根据登录账号的真实岗位、班级和任课科目限定查询范围。
2. **先澄清歧义**。遇到同名学生或多场考试时，教师可补充学号、班级或学期。Java 保留已确认的查询条件。
3. **预览后确认**。对话发起的写操作先展示预览。教师确认后，Java 再次核验权限及原记录。成绩更正与换课进入审批流程，审核通过后才更新业务记录。

### 技术栈

| 层次 | 版本与依赖 | 依据 |
| --- | --- | --- |
| 前端 | Vue `^3.5.0`、Vite `^7.2.0`、Markdown-it `^14.1.0`、KaTeX `^0.16.21` | [package.json](./frontend/package.json) |
| 业务服务 | Java 17、Spring Boot 3.5.8、Spring JDBC、Spring Data Redis | [pom.xml](./backend/pom.xml) |
| AI 服务 | FastAPI 0.121.3、Uvicorn 0.38.0、deepseek-harness-sdk 0.2.2rc2 | [requirements.txt](./ai-service/requirements.txt) |
| 文档与媒体 | python-docx 1.2.0、python-pptx 1.0.2、openpyxl 3.1.5、pypdf 6.10.2、imageio-ffmpeg 0.6.0 | [requirements.txt](./ai-service/requirements.txt) |
| 数据服务 | MySQL 8.4、Redis 7.4 Alpine | [compose.yaml](./compose.yaml) |

## 快速开始

### 1. 准备环境

在 Windows 上安装 PowerShell 7.2+、JDK 17、Node.js 22.12+（含 npm）和 Python 3.11，确保 `pwsh`、`java`、`node`、`npm` 和 `python` 在终端可用。使用容器时请启动 Docker Desktop，确认 Docker Compose 支持 `--wait`。首次安装需要联网下载依赖。

[run.ps1](./run.ps1) 优先使用系统 Maven，找不到时自动下载 Maven 3.9.11 到 `.tools`。以下命令均从仓库根目录的 PowerShell 7 执行。

### 2. 创建并编辑配置

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
notepad.exe .env
```

**启动前必须替换 `MYSQL_PASSWORD` 的占位值，使用 Compose 时还必须替换 `MYSQL_ROOT_PASSWORD`。** 使用两个不同的随机密码。启用在线生成时，将对应密钥字段填为自己的有效 API 密钥。只体验教务和离线样例时，可先留空模型地址、名称和密钥。

按[配置示例](./.env.example)使用 `KEY=value` 格式，每行一项。脚本按字面读取值，建议使用不带引号的值，密码可用随机十六进制字符串。不要提交或分享 `.env`。

| 环境变量 | 默认值或配置方式 |
| --- | --- |
| `MYSQL_HOST`、`MYSQL_PORT` | `127.0.0.1`、`3307` |
| `MYSQL_DATABASE`、`MYSQL_USER` | `lessoncraft_demo`、`lessoncraft` |
| `MYSQL_PASSWORD`、`MYSQL_ROOT_PASSWORD` | 分别为业务账号与容器初始化用的 root 密码。Java 只使用业务账号。 |
| `REDIS_HOST`、`REDIS_PORT`、`REDIS_DATABASE`、`REDIS_PASSWORD` | `127.0.0.1`、`6380`、`0`、空密码。设置密码时客户端和服务端须一致。 |
| `ADMIN_INITIAL_PASSWORD`、`TEACHER_INITIAL_PASSWORD` | 可自行新增，每项至少 10 位。未设置时启动脚本会随机生成并追加到 `.env`。 |
| `MODEL_BASE_URL`、`MODEL_NAME`、`MODEL_API_KEY` | 教学模型配置。示例地址 `https://api.deepseek.com`，示例模型 `deepseek-flash`，以账号可用型号为准。 |
| `MODEL_VISION`、`MODEL_THINKING`、`MODEL_WEB_SEARCH` | 可选视觉能力声明，后两项控制深度思考与联网搜索，默认均为 `false`。 |
| `PPT_API_BASE_URL`、`PPT_API_KEY`、`PPT_LLM_MODEL` | 独立的课件服务地址、密钥与编排模型。示例模型为 `gemini-4-argon`，需按服务商支持情况调整。 |
| `PPT_IMAGE_MODEL`、`PPT_IMAGE_API_FORMAT` | 示例生图模型为 `gemini-nano-banana-2.1`。协议默认 `auto`，也可选 `openai_images`、`gemini_native` 或 `openai_chat`。 |
| `PPT_IMAGE_BASE_URL`、`PPT_IMAGE_API_KEY` | 默认复用 PPT 服务地址与密钥，生图服务不同时可分别覆盖。 |
| `OCR_COMMAND`、`OCR_LANG` | 本地 Tesseract 可执行文件路径与识别语种，默认语种为 `chi_sim+eng`。 |
| `AI_PORT`、`JAVA_PORT` | 默认 `8000`、`8080`。脚本据此生成 Java 使用的 `AI_URL` 和 Vite 使用的 `JAVA_API_URL`。 |

### 3. 启动数据库与应用

**首次使用 Docker Desktop**，保存配置后执行一条命令即可启动数据库、安装依赖、打包 Java 并启动三个应用服务。

```powershell
pwsh -File .\run.ps1 -Setup -StartDatabases
```

如果希望先检查数据库，可将上面的命令拆成以下三步。

```powershell
docker compose up -d --wait
docker compose ps
pwsh -File .\run.ps1 -Setup
```

**使用已有 MySQL 和 Redis** 时，先创建独立空库，授予业务账号建表与读写权限，按实际连接信息修改 `.env`，只执行 `pwsh -File .\run.ps1 -Setup`。Java 首次启动会初始化表与虚构演示记录。

启动成功后打开 **[http://127.0.0.1:5173/](http://127.0.0.1:5173/)**。

### 4. 登录演示账号

| 用户名 | 初始密码所在字段 | 建议体验 |
| --- | --- | --- |
| `teacher` | `TEACHER_INITIAL_PASSWORD` | 打开「教案设计」生成示例，再继续制作课件。切换到教务查看所带班级。 |
| `admin` | `ADMIN_INITIAL_PASSWORD` | 在「账号管理」查看岗位与任课权限，检查考试配置和待审核申请。 |

在本机打开 `.env` 查看脚本生成的密码。初始密码仅用于账号初始化，后续修改环境变量不会重置已有密码。教师密码可由管理员在「账号管理」中重设。

### 5. 日常启动与停止

```powershell
# 数据库已经运行时启动应用
pwsh -File .\run.ps1

# 如果数据库容器也需要启动，改用这一条
pwsh -File .\run.ps1 -StartDatabases
```

```powershell
# 停止脚本管理的前端、Java 和 AI 服务
pwsh -File .\run.ps1 -Stop

# 需要同时停用本项目的数据库容器时执行
docker compose stop
```

MySQL 数据保存在 `mysql-data` 命名卷。Compose 中的 Redis 未开启持久化，重启后需要重新登录。

### 默认端口

| 服务 | 本机端口 | 用途 |
| --- | --- | --- |
| Vue / Vite | `5173` | 浏览器入口，`/api` 代理至 Java，端口被占用时启动失败 |
| Spring Boot | `8080` | 业务 API，健康检查 `/api/health` |
| FastAPI | `8000` | AI 与文档服务，健康检查 `/health` |
| MySQL | `3307` | 映射容器 `3306` |
| Redis | `6380` | 映射容器 `6379` |

默认均绑定 `127.0.0.1`，适合本机体验与开发。连接配置见 [application.properties](./backend/src/main/resources/application.properties) 与 [Vite 配置](./frontend/vite.config.js)。

## 手动分模块开发

先确保数据库已启动。若脚本已启动应用，先执行 `pwsh -File .\run.ps1 -Stop` 释放端口。以下方式需要系统 Maven，或把 `mvn.cmd` 换成脚本下载的 `.\.tools\apache-maven-3.9.11\bin\mvn.cmd`。

首次手动运行且未经过一键启动时，先在 `.env` 中补齐两个至少 10 位的初始密码，并安装依赖。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r ai-service/requirements.txt
npm.cmd --prefix frontend ci
```

在仓库根目录打开三个 PowerShell 终端，**每个终端先执行下面的配置加载代码**。手动启动不会执行 `run.ps1` 中的环境变量设置。

```powershell
foreach ($line in Get-Content .env -Encoding UTF8) {
    if ($line -match '^\s*([A-Za-z][A-Za-z0-9_]*)=(.*)$') {
        [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2].Trim(), 'Process')
    }
}
$env:AI_URL = "http://127.0.0.1:$env:AI_PORT"
$env:JAVA_API_URL = "http://127.0.0.1:$env:JAVA_PORT"
$env:PYTHONIOENCODING = 'utf-8'
```

然后依次启动各模块，保留各自的终端以查看日志，按 `Ctrl+C` 停止对应服务。

```powershell
# 终端 1 · FastAPI
.\.venv\Scripts\python.exe -m uvicorn main:app --app-dir ai-service --host 127.0.0.1 --port $env:AI_PORT --reload
```

```powershell
# 终端 2 · Spring Boot
mvn.cmd -f backend/pom.xml spring-boot:run
```

```powershell
# 终端 3 · Vue
npm.cmd --prefix frontend run dev
```

## 常见问题

| 现象 | 排查方法 |
| --- | --- |
| 启动提示密码未设置或 MySQL 拒绝连接 | 检查两个占位密码是否已替换，再运行 `docker compose ps`。已有数据卷沿用初始化时的账号密码，修改 `.env` 不会同步修改库内密码。 |
| 端口占用或服务启动超时 | 先停止旧应用，检查 `.runtime` 中的 `ai.error.log`、`java.log` 和 `frontend.error.log`。修改 `AI_PORT` 或 `JAVA_PORT` 后重新启动，前端需释放 `5173`。 |
| Redis 检查失败 | 核对主机、端口和密码。脚本要求 Java 的 `/api/health` 返回 `redis` 为 `ok`，失败时会停止本次启动的应用。 |
| Java 代码修改后没有生效 | 普通启动会复用已存在的 JAR。执行 `pwsh -File .\run.ps1 -Setup` 重新打包。 |
| 对话返回样例，或课件有文字却没有插图 | 分别检查 `MODEL_*`、`PPT_*` 和 `PPT_IMAGE_*`。确认模型名称、密钥权限与生图协议匹配，重启后在课件页重试配图。 |
| 扫描件没有正文，或微课合成失败 | 扫描件检查视觉模型或 Tesseract 语言包。微课请确认本机 PowerPoint 能打开课件，且 Windows 已安装可用的中文桌面语音。 |

## 仓库结构

```text
.
├── frontend/              Vue 工作台与教务页面
├── backend/               Spring Boot 业务 API、权限、审批与持久化
├── ai-service/            FastAPI、Agent、资料解析与文档生成
│   ├── skills/            教学任务与课件设计规则
│   ├── slide_templates/   课件主题、组件和第三方许可
│   └── tests/             AI 服务测试
├── scripts/               题库导入工具
├── docs/assets/           9 张静态展示图、1 份 GIF 动图与 1 份 MP4 原片
├── .env.example           环境变量示例
├── compose.yaml           MySQL 与 Redis 服务
├── run.ps1                Windows 安装、启动与停止脚本
└── LICENSE                MIT 许可证
```

## 致谢

感谢以下项目以 MIT 协议开放课件设计资源。[课堂主题库](./ai-service/slide_templates/) 保留了相应的版权与许可声明。

- **PPT Master** 为课堂主题、版式、图解组件和教学配图提供设计参考。参见 [PPT Master 许可](./ai-service/slide_templates/PPT-Master-LICENSE.txt)。
- **SlideForge** 提供开源 PowerPoint 模板资源。参见 [SlideForge 许可](./ai-service/slide_templates/slideforge/LICENSE)。

## 开源协议

课工坊采用 [MIT License](./LICENSE)。使用、修改和分发时请保留相应的版权与许可声明。
