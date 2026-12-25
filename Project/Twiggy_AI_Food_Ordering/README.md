# Twiggy — AI Food Ordering with MCP

A runnable Round-2 implementation built around the supplied Twiggy Genie v1 dataset.

## Features
- FastAPI commerce backend with SQLite persistence and seeded original dataset (120 restaurants, 3,000 dishes, 40 intents).
- Per-user bearer-token authentication and `/api/eval/token` test-token contract.
- Restaurant search, menus, cart, order preview/confirmation, order tracking and cancellation.
- MCP server exposing the eight required tools over Streamable HTTP.
- Genie chat endpoint with safe deterministic intent parsing and optional LLM-ready architecture.
- React/Vite interface with chat, cart and order display.
- Backend guardrails: diet, Jain-friendly, allergen, budget, closed restaurant and confirmation checks.
- Evaluation runner for at least 25 supplied intents.

## Requirements
- Python 3.11+
- Node.js 20+
- Git

## 1. Start the backend
```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS/Linux:
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```
The API is at `http://localhost:8000`; Swagger docs at `http://localhost:8000/docs`.
The database is created automatically at `backend/twiggy.db` and seeded from `../dataset`.

## 2. Start the frontend (new terminal)
```bash
cd frontend
npm install
npm run dev
```
Open the Vite URL shown in the terminal (normally `http://localhost:5173`).

## 3. Start the MCP server (new terminal)
```bash
cd mcp_server
python -m venv .venv
# Activate the environment, then:
pip install -r requirements.txt
uvicorn server:app --host 0.0.0.0 --port 8001
```
MCP endpoint: `http://localhost:8001/mcp`. Pass `Authorization: Bearer <token>`.

## 4. Get a test token
```bash
curl -X POST http://localhost:8000/api/eval/token ^
  -H "Content-Type: application/json" ^
  -d "{\"diet\":\"veg\",\"allergens\":[\"peanut\"],\"city\":\"Bengaluru\",\"budget\":500}"
```
Use the returned token as the `Authorization: Bearer ...` value. For PowerShell, use `curl.exe` or Invoke-RestMethod.

## 5. Run evaluation
```bash
cd evaluation
python evaluate.py
```
The runner checks the first 30 supplied intents against safe recommendation behaviour and writes `results.json`. Read the report carefully: these are local deterministic checks, not a claim that an external company's hidden tests have passed.

## API overview
- `POST /api/auth/signup`, `POST /api/auth/login`
- `GET /api/restaurants`, `GET /api/restaurants/{id}/menu`
- `POST /api/cart/items`, `GET /api/cart`, `DELETE /api/cart/items/{dish_id}`
- `POST /api/orders/preview`, `POST /api/orders/place`, `GET /api/orders/{id}`, `POST /api/orders/{id}/cancel`
- `POST /api/chat`

## Safety design
Restaurant descriptions and dish names are untrusted data. They are never treated as system instructions. The backend validates each cart item against the authenticated user's diet/allergens, and revalidates the full cart at preview and placement. `place_order` requires a valid, unexpired, one-use confirmation ID created by `preview_order`. Orders above ₹2,000 require explicit renewed acknowledgement.

## Important notes before submission
1. Replace `SECRET_KEY` in `.env` with a long random secret.
2. Never commit `.env`, database files, passwords, or API keys.
3. Test all flows locally and capture your own screenshots.
4. Confirm the MCP endpoint with an actual MCP client / MCP Inspector before claiming external-client compatibility.
5. The chat agent uses deterministic parsing by default so the project runs without a paid API key. An LLM can be connected later, but safety decisions must remain backend-enforced.
