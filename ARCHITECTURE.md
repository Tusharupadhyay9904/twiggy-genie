# Twiggy Genie Architecture 
 
Client (Browser / MCP Client) --> FastAPI Server (server.py: REST + /mcp) --> Core/Genie (core.py, genie.py) --> SQLite (twiggy_fresh.db) 
 
- Data model: users, restaurants, menus, carts, orders, diet/allergen/budget guardrails. 
- Trade-offs: local SQLite can reset on container restarts; safe fallback when ANTHROPIC_API_KEY is unset.
