# Twiggy Genie (Final Complete Build)

Run:
```
pip install -r requirements.txt
export ANTHROPIC_API_KEY=your_key
python test_core.py
uvicorn server:app --host 0.0.0.0 --port 8000
```

## Verification
- Core tests: PASSED
- Endpoints: / (200), /mcp (406), /api/restaurants (401)
- eval.py: Blocked by 401 authentication_error (ANTHROPIC_API_KEY empty in .env)

- Fresh DB check: twiggy_fresh.db (diet option synced to eggetarian)
