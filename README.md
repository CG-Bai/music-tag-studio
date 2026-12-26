# MusicTag Studio Web

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?logo=docker&logoColor=white)](Dockerfile)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](requirements.txt)

一款轻量级、完全开源自托管的浏览器端**音乐元数据、高清专辑封面与同步 LRC 歌词刮削工作台**，专为 **Docker / 1Panel / NAS** 环境设计。

---

## 界面预览

### 三栏可视化工作台
![MusicTag Studio 工作台主界面](image/image01.png)

### 批量刮削预览与对照确认
![批量刮削预览与对比界面](image/image02.png)

---

## 核心特性

### 1. 灵活的音乐管理与跨端工作流
- **服务器目录直连 + URL 同步**：左侧栏直接展示挂载的 `/music` 目录，路径自动同步至浏览器地址栏（如 `/001`），支持鼠标侧键前进/后退切换目录与 `F5` 刷新定位。
- **三种目录视图 + 自定义排序**：支持 **`列表`（带封面缩略图）**、**`图标`（封面网格）**、**`文件名`（紧凑纯源文件名）** 三种视图，并可按文件名、歌名、歌手、专辑、年份、时长、修改时间、文件大小进行正序/倒序排序。
- **高效滑动多选**：每首歌曲左侧提供宽大勾选热区，支持**按住鼠标左键上下滑动连续多选 / 取消多选**。
- **全页面拖拽导入（本机暂存区）**：可直接从 Windows / macOS 文件管理器将单首或多首音频拖入浏览器窗口，文件仅暂存于容器临时目录 `/tmp/mts_temp`，**绝不污染服务器 `/music` 目录**。
- **两种保存方式**：支持「保存写入原文件」直接修改服务器曲库，也支持「仅下载修改版」在不改动服务器原文件的前提下直接导出修改后的音频到本机。

### 2. 10 大多源并发在线刮削
- **内置免配置音源**：**酷狗音乐**、**QQ音乐**、**网易云音乐**、**酷我音乐**、**咪咕音乐**、**iTunes（中/美区高清封面）**、**Deezer**、**LRCLIB（同步歌词）**、**MusicBrainz / Cover Art Archive**。
- **可选扩展音源**：**Spotify**（在后台管理页面填写 Spotify Developer API 凭证即可启用）。
- **四标签精准匹配**：
  - **`全部`**：一键同时填入元数据 + 高清封面 + 同步歌词；
  - **`元数据` / `封面` / `歌词`**：按需单独替换；右侧歌词卡片支持全文滚动与底部拖动拉长预览。
- **批量刮削安全审核**：批量刮削采用「**先预览对比 → 人工移除错误项 → 确认保存**」三步机制，左右对照原文件与新结果，双侧歌词框联动拉长，避免误覆盖。

### 3. 全格式音频读写与精致交互
- 支持 **`FLAC`**、**`MP3`（ID3v2.3）**、**`M4A / MP4`**、**`OGG`**、**`OPUS`**、**`WAV`** 标签、内嵌封面与内嵌歌词写入。
- 内置深/浅色自适应音频试听播放器、本地封面上传、本地 `.lrc`/`.txt` 歌词导入（自动兼容 UTF-8 / GBK）、三栏可左右拖动调宽、歌词框底部整条可上下拉长、固定底部操作栏。

---

## 快速部署

### 方式一：使用 Docker Compose / 1Panel 源码构建部署（推荐）

1. 克隆或上传本项目到服务器（例如 `/opt/1panel/apps/music-tag-studio`）：
   ```bash
   git clone https://github.com/CG-Bai/music-tag-studio.git music-tag-studio
   cd music-tag-studio
   ```
2. 编辑 `docker-compose.yml`（将宿主机端口与音乐目录修改为实际路径）：
   ```yaml
   services:
     music-tag-studio:
       build: .
       image: music-tag-studio:latest
       container_name: music-tag-studio
       restart: unless-stopped
       ports:
         # 冒号左边可改为任意未占用端口，右边 8080 保持不变
         - "18080:8080"
       environment:
         - TZ=Asia/Shanghai
         - AUTH_ENABLED=true
       volumes:
         # 左侧改为你服务器上的真实音乐目录绝对路径
         - /opt/data/music:/music
         - /opt/music-tag-studio/data:/data
   ```
3. 启动服务（或在 **1Panel → 容器 → 编排** 中创建编排）：
   ```bash
   docker compose up -d --build
   ```
4. 在防火墙/安全组放行对应端口（如 `18080`），浏览器打开 `http://你的服务器IP:18080`，首次访问直接注册管理员账号即可开始使用。

---

### 方式二：使用 GitHub Actions 自动构建的 GHCR 镜像

本项目已内置 `.github/workflows/docker-publish.yml`，推送代码到 GitHub `main` 分支后会自动构建 `linux/amd64` 与 `linux/arm64` 双架构镜像并发布至 GitHub Container Registry（GHCR）。

在 1Panel 编排中直接拉取使用：
```yaml
services:
  music-tag-studio:
    image: ghcr.io/cg-bai/music-tag-studio:latest
    container_name: music-tag-studio
    restart: unless-stopped
    ports:
      - "18080:8080"
    environment:
      - TZ=Asia/Shanghai
      - AUTH_ENABLED=true
    volumes:
      - /你的服务器音乐目录:/music
      - /opt/music-tag-studio/data:/data
```

---

### 方式三：本地打包 `.tar` 离线导入 1Panel

```bash
docker pull --platform linux/amd64 ghcr.io/cg-bai/music-tag-studio:latest
docker save -o music-tag-studio.tar ghcr.io/cg-bai/music-tag-studio:latest
```
在 **1Panel → 容器 → 镜像 → 导入镜像** 上传 `music-tag-studio.tar`，再通过编排以 `image: music-tag-studio:latest` 启动即可。

---

### 方式四：Windows 独立桌面版（免 Docker，双击即用）

- 直接前往本仓库右侧 **[Releases](https://github.com/CG-Bai/music-tag-studio/releases)** 下载最新打包好的 `MusicTagStudio-Windows-x64.exe`，双击即开独立桌面窗口（无需安装 Python 或 Docker，默认浅色外观，支持深/浅色标题栏同步）。
- 支持选择单个/多个本地文件夹或单首音频，或直接将文件夹/歌曲拖入窗口按目录层级浏览，修改后直接原位保存写入本机原文件。
- 如需本机自行打包：
  ```powershell
  pip install -r requirements-desktop.txt
  .\scripts\build_windows.ps1
  ```

---

## 环境变量说明

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `MUSIC_DIR` | `/music` | 容器内音乐库根目录 |
| `DATA_DIR` | `/data` | 容器内持久化目录（存放 `auth.json` 与 `history.db`） |
| `TEMP_UPLOAD_DIR` | `/tmp/mts_temp` | 容器内本机拖拽/上传音频的临时暂存区 |
| `AUTH_ENABLED` | `true` | 是否开启登录认证（内网纯本地自用可设为 `false`） |
| `APP_USERNAME` | *(空)* | 可选；留空则首次打开网页由浏览器注册管理员账号 |
| `APP_PASSWORD` | *(空)* | 可选；仅在希望通过环境变量固定登录密码时设置 |
| `REQUEST_TIMEOUT` | `12` | 外部刮削接口单次请求超时时间（秒） |

---

## 免责声明

- 本项目仅用于个人本地音乐文件的元数据整理、封面补全与学习研究，**不提供任何音频文件的下载、抓取、存储或分发服务**。
- 在线检索获取的歌曲元数据、专辑封面与歌词内容均来自对应平台的公开接口，相关版权归原著作权方及各平台所有。

## 开源协议

本项目基于 **[GNU General Public License v3.0 (GPL-3.0)](LICENSE)** 协议开源。
