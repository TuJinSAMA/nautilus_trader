# NautilusTrader UI - 环境配置指南

本文档说明如何使用 `uv` 配置开发环境并启动前后端。

## 前置要求

- **Python 3.12+**
- **uv** (Python 包管理器)
- **PostgreSQL 15+**
- **Redis 7+** (可选，用于缓存)
- **Node.js 20+** (前端)
- **pnpm** 或 **npm** (前端包管理器)

---

## 一、后端配置（使用 uv）

### 1. 安装 uv（如果还没安装）

```bash
# macOS/Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# 或使用 pip
pip install uv
```

### 2. 进入后端目录并创建虚拟环境

```bash
cd nautilus_ui/backend

# 创建虚拟环境并安装依赖
uv venv
source .venv/bin/activate  # macOS/Linux
# 或 .venv\Scripts\activate  # Windows

# 安装所有依赖
uv pip install -e .
```

### 3. 配置环境变量

```bash
# 复制环境变量模板
cp .env.example .env

# 编辑 .env 文件，填入实际值
# 必须配置的关键项：
# - OPENROUTER_API_KEY: 从 https://openrouter.ai 获取
# - JWT_SECRET_KEY: 生成一个安全的密钥（可以用 openssl rand -hex 32）
# - DATABASE_URL: PostgreSQL 连接字符串
```

### 4. 创建 PostgreSQL 数据库

```bash
# 连接到 PostgreSQL（使用 psql 或其他客户端）
psql -U postgres

# 执行以下 SQL：
CREATE DATABASE nautilus_ui;
CREATE USER nautilus WITH PASSWORD 'nautilus';
GRANT ALL PRIVILEGES ON DATABASE nautilus_ui TO nautilus;

# 退出 psql
\q
```

### 5. 运行数据库迁移

```bash
# 确保虚拟环境已激活
cd nautilus_ui/backend
source .venv/bin/activate

# 生成初始迁移
alembic revision --autogenerate -m "Initial migration"

# 执行迁移
alembic upgrade head
```

### 6. 启动后端开发服务器

```bash
# 方式 1: 使用 uvicorn（推荐开发模式）
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# 方式 2: 使用 Python 直接运行
python -m uvicorn app.main:app --reload

# 访问 http://localhost:8000 查看 API
# 访问 http://localhost:8000/docs 查看 Swagger 文档
```

---

## 二、前端配置

### 1. 进入前端目录

```bash
cd nautilus_ui/frontend
```

### 2. 安装依赖

```bash
# 使用 npm
npm install

# 或使用 pnpm（推荐）
pnpm install
```

### 3. 启动开发服务器

```bash
# 使用 npm
npm run dev

# 或使用 pnpm
pnpm dev

# 访问 http://localhost:5173
```

---

## 三、完整启动流程

### 启动顺序

**终端 1 - PostgreSQL:**
```bash
# macOS (使用 Homebrew)
brew services start postgresql@15

# Linux
sudo systemctl start postgresql
```

**终端 2 - Redis（可选）:**
```bash
# macOS
brew services start redis

# Linux
sudo systemctl start redis
```

**终端 3 - 后端:**
```bash
cd nautilus_ui/backend
source .venv/bin/activate
uvicorn app.main:app --reload --port 8000
```

**终端 4 - 前端:**
```bash
cd nautilus_ui/frontend
npm run dev
```

### 验证安装

**后端验证:**
```bash
# 健康检查
curl http://localhost:8000/health

# 查看 API 文档
open http://localhost:8000/docs

# 注册用户测试
curl -X POST http://localhost:8000/api/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"test@example.com","password":"password123"}'
```

**前端验证:**
```bash
# 访问 http://localhost:5173
# 应该看到应用界面
```

---

## 四、常见问题

### 1. uv 安装依赖失败

```bash
# 清理缓存
uv cache clean

# 重新安装
uv pip install -e . --reinstall
```

### 2. 数据库连接失败

```bash
# 检查 PostgreSQL 是否运行
psql -U postgres -c "SELECT version();"

# 检查 .env 中的 DATABASE_URL 格式
# 格式: postgresql+asyncpg://用户名:密码@主机:端口/数据库名
```

### 3. 端口被占用

```bash
# 查看端口占用
lsof -i :8000  # 后端
lsof -i :5173  # 前端

# 杀掉进程
kill -9 <PID>
```

### 4. 虚拟环境问题

```bash
# 删除虚拟环境重新创建
rm -rf .venv
uv venv
source .venv/bin/activate
uv pip install -e .
```

---

## 五、开发工具推荐

### 后端开发

```bash
# 运行测试
pytest tests/

# 代码格式化
black app/

# 代码检查
ruff check app/

# 类型检查
mypy app/
```

### 前端开发

```bash
# 代码格式化
npm run format

# 代码检查
npm run lint

# 构建生产版本
npm run build
```

---

## 六、生产部署（Docker）

参考 `docker/` 目录下的配置文件：

```bash
cd nautilus_ui/docker

# 构建并启动所有服务
docker-compose up -d

# 查看日志
docker-compose logs -f

# 停止服务
docker-compose down
```

---

## 七、环境变量说明

### 后端关键配置

| 变量名 | 说明 | 示例值 |
|--------|------|--------|
| `OPENROUTER_API_KEY` | OpenRouter API 密钥 | `sk-or-...` |
| `JWT_SECRET_KEY` | JWT 签名密钥 | `your-secret-key` |
| `DATABASE_URL` | PostgreSQL 连接字符串 | `postgresql+asyncpg://...` |
| `REDIS_URL` | Redis 连接字符串 | `redis://localhost:6379/0` |
| `ENVIRONMENT` | 环境 | `development` 或 `production` |

### 前端关键配置

| 变量名 | 说明 | 示例值 |
|--------|------|--------|
| `VITE_API_BASE_URL` | 后端 API 地址 | `http://localhost:8000` |

---

## 八、下一步

配置完成后，您可以：

1. **测试认证流程**: 注册 → 登录 → 获取当前用户信息
2. **创建第一个 Instrument**: 定义交易品种
3. **上传数据**: 上传 CSV/Excel 并转换为 Parquet
4. **生成策略**: 通过 AI Agent 生成交易策略
5. **运行回测**: 执行回测并查看结果

祝开发顺利！🚀