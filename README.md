# MusicTag Studio

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Windows](https://img.shields.io/badge/Windows-Desktop%20EXE-0078D6?logo=windows&logoColor=white)](https://github.com/CG-Bai/music-tag-studio/releases)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?logo=docker&logoColor=white)](Dockerfile)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](requirements.txt)

一款轻量级、完全开源的**音乐元数据、高清专辑封面与同步 LRC 歌词刮削工作台**，同时提供 **Windows 独立原生桌面版（免安装单文件 `.exe`）** 与 **Docker / 1Panel / NAS 自托管网页版**，一套核心引擎满足本机整理与服务器曲库管理两种场景。

| 版本形态 | 适用场景 | 核心特点 |
| --- | --- | --- |
| **Windows 桌面版** | Windows 10 / 11 个人电脑本地曲库 | 单文件 `.exe` 双击即用，免登录、默认浅色模式、原生标题栏跟随深/浅色切换、支持多文件夹分层导入与原位写入 |
| **Docker / 1Panel 网页版** | Linux 服务器 / 1Panel / NAS 远程访问 | 浏览器随时管理 `/music` 曲库、首次访问注册管理员、支持本机暂存区拖拽导入与「仅下载修改版」 |

---

## 界面预览

### 三栏可视化工作台与实时滚动歌词播放器
![MusicTag Studio 工作台主界面](image/image01.png)

### 双栏批量刮削预览、前后对照与候选切换
![批量刮削预览与对比界面](image/image02.png)

---

## 核心特性

### 1. Windows 独立桌面版专属体验
- **免安装单文件**：基于原生桌面窗口封装，无需安装 Python 或 Docker，下载 [Releases](https://github.com/CG-Bai/music-tag-studio/releases) 中的 `MusicTagStudio-Windows-x64.exe` 双击即用。
- **启动纯净空白 + 多文件夹分层展示**：打开软件保持空白列表；可点击顶部「选择文件夹」「打开本地文件」或直接从资源管理器拖入单个/多个文件夹与歌曲。导入多个文件夹时**按独立文件夹层级展示**，不会将多个目录的歌曲混在一个列表中；支持单项移除与「清空列表」（绝不删除磁盘原文件）。
- **直接修改本机原文件**：无多余暂存区，刮削确认后点击「保存写入原文件」直接原位写入；支持一键「打开所在位置」在 Windows 资源管理器中定位文件。
- **原生深/浅色标题栏同步**：默认浅色外观，切至深色模式时 Windows 顶部原生标题栏自动同步为深色。

### 2. Docker / 1Panel 网页版专属体验
- **服务器目录直连 + URL 路径同步**：左侧栏直接展示挂载的 `/music` 目录，路径同步至浏览器地址栏（如 `/001`），支持鼠标侧键前进/后退与 `F5` 刷新定位。
- **本机暂存区拖拽导入**：从本地电脑将音频拖入浏览器页面时，文件仅暂存于容器临时区 `/tmp/mts_temp`，**不会污染服务器 `/music` 目录**；支持「仅下载修改版」直接导出到本机。
- **首次访问注册 + 独立后台管理**：支持浏览器首次打开注册管理员账号，独立 `/admin` 后台页面记录历次刮削与保存操作，并可管理账号信息与 Spotify 密钥。

### 3. 10 大多源并发在线刮削与批量审核
- **内置免配置音源**：**酷狗音乐**、**QQ音乐**、**网易云音乐**、**酷我音乐**、**咪咕音乐**、**iTunes（中/美区高清封面）**、**Deezer**、**LRCLIB（同步歌词）**、**MusicBrainz / Cover Art Archive**。
- **可选扩展音源**：**Spotify**（在后台管理页面配置 Spotify Developer API 凭证即可启用）。
- **四标签精准匹配**：`全部`（一键同时填入元数据 + 高清封面 + 同步歌词）、`元数据`、`封面`、`歌词`；刮削源菜单支持按住鼠标左键上下滑动多选。
- **批量刮削双栏安全审核**：采用「**预览对比 → 单曲切换候选 / 移除错误项 → 确认保存**」流程，左右直观对比原文件与刮削结果，避免误覆盖。

### 4. 实时滚动歌词校对与精致交互
- **内置同步歌词播放器**：中间栏拆分为上方标签编辑卡与下方同步歌词播放器，可拖动中间分隔条自由调整上下高度；播放歌曲时实时滚动高亮当前歌词，点击任意歌词行即可跳转校对时间轴，确认准确后再保存。
- **三种视图 + 滑动多选 + 自定义排序**：左侧支持 **`列表`（带封面）**、**`图标`（封面网格）**、**`文件名`（紧凑纯文件名）** 三种视图，支持按文件名/歌名/歌手/专辑/年份/时长/修改时间/文件大小正序或倒序排列，左侧热区支持按住鼠标左键滑动连续多选。
- **全格式音频读写**：支持 **`FLAC`**、**`MP3`（ID3v2.3）**、**`M4A / MP4`**、**`OGG`**、**`OPUS`**、**`WAV`** 标签、内嵌封面、内嵌歌词及可选 `.lrc` 文件导出（支持导入本地 `.lrc` / `.txt`）。
- **中英双语 + 新版本推送提醒**：右上角统一设置图标菜单集成中英切换、深/浅色切换、后台管理、检查更新与项目主页；发布新版本后自动提醒更新。

---

## 快速开始

### 一、Windows 独立桌面版（推荐本机使用）

#### 直接下载成品（推荐）
1. 前往本仓库 **[GitHub Releases](https://github.com/CG-Bai/music-tag-studio/releases)** 页面。
2. 下载最新版本的 **`MusicTagStudio-Windows-x64.exe`**。
3. 双击运行即可打开独立窗口，拖入文件夹/歌曲或点击顶部「选择文件夹」「打开本地文件」开始刮削。

> 系统要求：Windows 10 / 11（64 位，系统自带 Microsoft Edge WebView2 运行时即可）。

#### 本机从源码自行打包 `.exe`
```powershell
git clone https://github.com/CG-Bai/music-tag-studio.git
cd music-tag-studio
pip install -r requirements-desktop.txt
.\scripts\build_windows.ps1
```
构建完成后将在 `dist\MusicTagStudio.exe` 生成独立单文件可执行程序。

---

### 二、Docker / 1Panel / NAS 部署

#### 方式 1：直接拉取 GHCR 预构建镜像（推荐）

本项目内置 GitHub Actions 自动构建 `linux/amd64` 与 `linux/arm64` 双架构镜像。在 **1Panel → 容器 → 编排** 或服务器 `docker-compose.yml` 中直接使用：

```yaml
services:
  music-tag-studio:
    image: ghcr.io/cg-bai/music-tag-studio:latest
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
      - /你的服务器音乐目录:/music
      - /opt/music-tag-studio/data:/data
```

启动后在防火墙放行对应端口（如 `18080`），浏览器打开 `http://你的服务器IP:18080`，首次访问直接注册管理员账号即可使用。

#### 方式 2：使用源码构建部署

```bash
git clone https://github.com/CG-Bai/music-tag-studio.git music-tag-studio
cd music-tag-studio
# 修改 docker-compose.yml 中的端口与 /music 挂载路径后启动
docker compose up -d --build
```

#### 方式 3：本地打包 `.tar` 离线导入 1Panel

```bash
docker pull --platform linux/amd64 ghcr.io/cg-bai/music-tag-studio:latest
docker save -o music-tag-studio.tar ghcr.io/cg-bai/music-tag-studio:latest
```
在 **1Panel → 容器 → 镜像 → 导入镜像** 上传 `music-tag-studio.tar`，再通过编排以 `image: music-tag-studio:latest` 启动即可。

---

## 环境变量说明（Docker 版）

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
