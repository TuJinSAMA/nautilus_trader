# NautilusTrader UI - Backend

Backend API for NautilusTrader Web UI - a FastAPI + React application with LangGraph-powered Agent.

## Setup

### Prerequisites

- Python 3.12+
- PostgreSQL 15+
- Redis 7+

### Installation

1. Create a virtual environment:
   ```bash
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

3. Copy environment file:
   ```bash
   cp .env.example .env
   # Edit .env with your configuration
   ```

4. Create PostgreSQL database:
   ```sql
   CREATE DATABASE nautilus_ui;
   CREATE USER nautilus WITH PASSWORD 'nautilus';
   GRANT ALL PRIVILEGES ON DATABASE nautilus_ui TO nautilus;
   ```

5. Run migrations:
   ```bash
   alembic revision --autogenerate -m "Initial migration"
   alembic upgrade head
   ```

6. Start the server:
   ```bash
   uvicorn app.main:app --reload
   ```

## API Endpoints

### Authentication
- `POST /api/auth/register` - Register new user
- `POST /api/auth/login` - Login and get access token
- `GET /api/auth/me` - Get current user info

### Instruments
- `GET /api/instruments` - List instruments
- `POST /api/instruments` - Create instrument

### Upload
- `POST /api/upload` - Upload CSV/Excel file

### Strategy
- `GET /api/strategy` - List strategies
- `POST /api/strategy` - Create strategy
- `GET /api/strategy/{id}` - Get strategy by ID
- `PUT /api/strategy/{id}` - Update strategy
- `DELETE /api/strategy/{id}` - Delete strategy

### Backtest
- `POST /api/backtest` - Start backtest
- `GET /api/backtest/{task_id}` - Get backtest status
- `GET /api/backtest/{task_id}/progress` - SSE progress stream

### WebSocket
- `WS /ws/chat` - Chat with AI agent

## Development

### Code Style

This project follows the same code style as NautilusTrader:
- Line length: 100 characters
- Python version: 3.12+
- Linting: Ruff
- Type checking: MyPy in strict mode

### Running Tests

```bash
pytest tests/
```

## Architecture

```
app/
├── api/              # FastAPI routers
├── core/             # Security, WebSocket, tenant isolation
├── models/           # SQLAlchemy models
├── services/         # Business logic
│   ├── agent/        # LangGraph agent tools
│   ├── openrouter_client.py
│   ├── data_transform.py
│   └── ...
└── main.py           # FastAPI app entry
```