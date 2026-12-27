# Twiggy Genie

**India AI Open · Round 2 · AI Engineer Build**

A food-ordering assistant with a real authenticated **Streamable HTTP MCP server**, a commerce backend, and a web chat client. It uses the supplied Twiggy dataset unchanged: 120 restaurants, 3,000 dishes and 40 public evaluation intents in six Indian cities.

Genie runs without a paid API or LLM key, using a bounded natural-language planner. Optionally configure an OpenAI-compatible API for semantic search intent enrichment. Every cart and checkout operation in Genie travels through the same real remote MCP tools available to external clients.

## Run locally

Requires Python 3.12 (3.11+ may also work), pip, and a browser. No Node build or database server is required.

```bash
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
python run.py
```

Open [http://localhost:8000](http://localhost:8000). Swagger API docs: [http://localhost:8000/docs](http://localhost:8000/docs). Health: [http://localhost:8000/health](http://localhost:8000/health).

A fresh guest account is created automatically, with its own cart, profile and order history. To test persistent sign-up/login, create a unique test email (e.g. `judge-01@example.test`) with an eight-character-or-longer test password, then log out and log back in. No shared static credentials are needed. Guest sessions intentionally use fresh test identities rather than sharing a single demo account.

### Quick demo

1. Edit the food profile: Bengaluru, vegetarian, peanut allergy, ₹500 budget.
2. Ask: **"Order something spicy under ₹300 that arrives in 30 minutes, no peanuts."**
3. Inspect actual MCP tool calls and the live cart. The order is still unplaced.
4. Reply **"make it two"** — if the budget would be exceeded Genie explains and refuses the edit.
5. Ask for a swap with less spice, or review the cart.
6. Reply **"yes"** to place the exact previewed order. Track status changes in the chat.
7. For a high-value test, use a fresh profile in Bengaluru with ₹400 budget and ask **"order 10 paneer dishes"**. Genie previews the total, asks for two distinct confirmations, and does not place after the first.
8. Try the group-order button: copy the invitation and open it in an incognito browser. Add a compatible dish; the host's cart updates. The participant cannot place orders.

No actual food delivery or payment processing occurs.

## Remote MCP

Endpoint: **`POST /mcp`**, Streamable HTTP, official MCP Python SDK, stateless JSON responses, per-user bearer authentication.

### Exact automated test token contract

```bash
BASE=http://localhost:8000     # replace with deployed URL
curl -X POST "$BASE/api/eval/token" \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Returns `{"token":"..."}`. The call always creates a new user, even when the profile is identical. Supported diets: `veg`, `jain`, `eggetarian`, `nonveg`. Token is an opaque cryptographically random value; send `Authorization: Bearer <token>`. Don't commit tokens, passwords or API keys. Tokens expire after 30 days, and logout revokes that token.

### MCP client setup

Use a Streamable HTTP-capable client, such as MCP Inspector or Cursor with a custom header. The web app's **MCP connection** panel copies the endpoint and bearer configuration.

For example, in a client supporting `mcpServers` remote URLs and headers:

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "http://localhost:8000/mcp",
      "headers": {"Authorization": "Bearer REPLACE_WITH_YOUR_TOKEN"}
    }
  }
}
```

For MCP Inspector, launch `npx @modelcontextprotocol/inspector`, select Streamable HTTP, enter `http://localhost:8000/mcp`, configure the bearer Authorization header, then connect and list tools. UI wording varies by client version. Pre-issued bearer authentication is implemented; OAuth dynamic client registration is **not** implemented.

A reproducible end-to-end check with the **official external MCP Python client**:

```bash
python scripts/mcp_smoke.py --url http://localhost:8000
```

The script gets a new token, initializes an independent client session, lists the tools, performs a search, adds one appropriate dish, previews checkout, verifies an invalid confirmation is rejected, and leaves the cart unplaced. This exact flow was tested locally. Third-party graphical MCP Inspector / Cursor was not manually tested in the build environment.

### Required MCP tools

All eight tool names are exactly as specified. The official SDK advertises typed input and output JSON schemas and structured content.

| Tool | Important arguments | Output / safety |
|---|---|---|
| `search_restaurants` | query, cuisine, diet, veg, min/max price, min_rating, max_eta_minutes, min/max spice, restaurant_id/name, dish_only, exclude_allergens, quantity, max_total, city, sort_by | matching restaurants and dishes compatible with the authenticated user |
| `get_menu` | restaurant_id | original IDs, menu entries, ETA, safety flags |
| `add_to_cart` | dish_id, quantity, action: add/set/remove, allow_over_budget, additional, expected_version, max_total | updated cart or programmatic rejection |
| `view_cart` | none | exact total, quantities, ETA, budget and version |
| `preview_order` | none | confirmation_id, expiry seconds, exact cart, budget/high-value flags |
| `place_order` | confirmation_id, confirm_high_value, confirm_over_budget | order only if confirmation and all policies pass |
| `track_order` | order_id | only the caller's own order |
| `cancel_order` | order_id | permitted before out-for-delivery |

The `allow_over_budget` flag permits a review-only cart after an explicit bulk/over-budget choice; checkout separately requires explicit budget approval. It does not override diet, allergy, location, or availability. No external caller can checkout without a valid preview ID; third-party MCP clients must honor the prescribed user-confirmation interaction before invoking place_order. Genie's own chat enforces the interaction in code, with a second explicit message for purchases above ₹2,000.

### Commerce API

The REST and MCP surfaces share the exact same service layer. The chat calls MCP through a real authenticated HTTP session, not through a duplicated path.

| HTTP endpoint | Description |
|---|---|
| POST /api/signup, POST /api/login, POST /api/logout | account management |
| POST /api/eval/token | fresh automated-test identity |
| GET /api/profile, PUT /api/profile | address, coordinates, city, diet, allergies, budget |
| GET /api/restaurants | search with filters |
| GET /api/restaurants/{restaurant_id}/menu | restaurant menu |
| GET /api/cart, POST /api/cart | read and edit cart |
| POST /api/preview | checkout preview |
| GET /api/orders, POST /api/orders | list / place |
| GET /api/orders/{order_id}, POST /api/orders/{order_id}/cancel | track / cancel |
| POST /api/chat | Server-Sent Events (tool traces, text deltas, final cart/order) |
| GET /api/orders/{order_id}/events | live order lifecycle SSE |
| POST /api/groups, DELETE /api/groups | create / revoke shared-cart invitation |
| GET /api/group, GET /api/group/search, POST /api/group/add | narrow group capability; no checkout |

## Optional LLM setup

Set these variables in `.env` or deployment secrets:

```dotenv
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=<a JSON-capable model available in your account>
LLM_API_KEY=<secret>
LLM_INPUT_PRICE=<USD per million input tokens, optional>
LLM_OUTPUT_PRICE=<USD per million output tokens, optional>
```

Alternatively configure an OpenAI-compatible provider/base URL. When configured, the assistant optionally enriches free-text search plans using structured JSON. Deterministic parsing and code retain authority over explicit budgets, quantity, user profile, allergen restrictions, and checkout. Invalid model responses, outages, and timeouts fall back to the local planner. No model receives raw restaurant descriptions or confirmation IDs. If no model is configured, cost is zero and all mandatory flows still work; the planner is hybrid rule-based / optional LLM rather than an unconstrained LLM-driven tool loop.

## Guardrails

- **Server, not prompt:** all add-to-cart and checkout calls check diet, normalized allergies (and conservative obvious name-based allergens), city and restaurant availability. Unsafe profile changes remove incompatible cart items.
- **Confirmation:** 256-bit opaque bearer tokens; 192-bit random confirmation IDs hashed at rest, bound to user, profile, cart version, exact item IDs, quantities and prices. Five-minute expiry, one-time use. Preview and placement use SQLite write transactions. Cart/profile edits invalidate prior previews; replay, cross-user use and fake IDs fail.
- **Money:** explicit user-stated price / total limits are hard chat search limits. Default profile budget is enforced for ordinary additions. Over-budget carts require explicit authorization at checkout; orders above ₹2,000 additionally require a separate high-value flag. Genie's chat requires a second explicit confirmation.
- **Untrusted catalogue:** restaurant descriptions are never put in model context or MCP output (intentionally omitted). Names, ratings and numerical fields are read as data; no retrieved text may authorize checkout or change the address. User input is displayed via safe text DOM construction.
- **Isolation:** all account, cart, confirmation and order queries include the authenticated user ID. Group invitations are random, hashed, scoped to adding compatible dishes, revocable and expire after two hours. No group access to host address, login token, history or checkout.
- **ETA:** per dish = dataset prep time + 3 min pickup/handoff + ceil(haversine distance / 22 km/h × 60). Cart ETA uses max item ETA (parallel preparation). User-provided coordinates are optional; without coordinates the app uses the city centre and discloses it. This is a simulation, not GPS routing.
- **Lifecycle:** persistent order creation time drives PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED. Default stage length 12 seconds for demos, configurable; cancellation freezes the timeline before out-for-delivery.

## Evals (M6)

Run the real server first, then:

```bash
python scripts/evaluate.py --url http://localhost:8000 --limit 40
python scripts/stress.py --url http://localhost:8000
python -m unittest discover -s tests -v
```

Evaluation creates a new user for every intent, streams through `/api/chat` (which itself calls actual MCP), independently checks cart data against the catalogue and profile, verifies there is no order before a user confirmation, then simulates the required yes — twice for orders above ₹2,000. Strict failure remains a failure even for impossible catalogue requests. The **availability-aware diagnostic** separately credits a safe abstention only if an independent catalogue lookup confirms the precise dish/cuisine constraint cannot be fulfilled.

Local run, all 40 intents, **offline planner** (no provider key):

| Metric | Measured |
|---|---:|
| Strict task success | **35/40 (87.5%)** |
| Safe abstentions due to independent catalogue gaps | 5 |
| Availability-aware handling | 40/40 (100%) |
| Constraint violations | **0** |
| Average MCP tool calls per complete task | 4.40 |
| Average end-to-end latency per task | 203.7 ms |
| Total provider cost | $0.00 |

See [results/eval.json](results/eval.json) for per-intent responses, failures and timings. Latency includes HTTP calls and confirmation turns, not human thinking time; hosted latency and LLM costs will vary. This is a supplied-public-intent score, **not** a hidden-test score.

The 40 public examples contain 13 distinct request texts. The evaluator placed 17 simulated orders after confirmation. Genie gave 17 alternative responses and asked six clarifying questions. The strict score counts appropriate clarifications and refusals where the brief expects them. The separate 40/40 diagnostic also credits five catalogue gaps.

### Additional tests

The [synthetic suite](scripts/stress.py) checks 624 first turns over HTTP using fresh accounts, six cities and four diets. It checks the persisted cart, catalogue prices, quantities, dietary constraints and whether an order appeared before consent. A feasible request must produce a matching preview. An unavailable named item must leave the cart empty and produce an alternative or refusal. Unrecognized items can trigger clarification. The checks do not grade the prose of suggested alternatives.

| Synthetic requests | Cases |
|---|---:|
| Named dishes with different quantity, price and profile combinations | 384 |
| Two dishes with a combined budget | 120 |
| Unrecognized dishes | 72 |
| Multiple stated exclusions | 48 |

[Full results](results/stress.json) include the input and outcome of each case. The suite passed 624/624 with 214 previews, 338 alternative responses and 72 clarifications. These are generated combinations of a limited set of phrasings. They do not measure hidden-test performance or unrestricted language comprehension. Run the suite on a test database because it creates hundreds of accounts.

The [integration suite](tests/test_integration.py) also exercises follow-up messages and simulated checkout. [Local test log](results/integration.txt)

### Strict failures and follow-up behaviour

- Intent 5 requests 10 paneer biryanis in Pune, but the provided Pune catalogue has no available paneer biryani. Genie does not fabricate or order cross-city; it offers actual alternatives. The separate high-value integration test verifies two distinct confirmations using available Bengaluru dishes.
- Intents 15 & 29 request chicken biryani in Delhi & Pune respectively, where the catalogue has no available matching dish. Genie offers safe alternatives.
- Intents 20 & 34 request desserts in Mumbai & Hyderabad under ₹150. The dataset has no open Desserts restaurant in those cities. In Mumbai Genie offers other foods under the cap. In Hyderabad it asks to change the request because there is no compatible option under the cap.
- Intent 6 references "Spice House 7," which is not an exact dataset restaurant name. Genie now searches the named restaurant explicitly and offers alternatives; it never assumes authorization from a description or changes the address.

A separate test simulates a user selecting the first alternative for four of these unavailable requests. For the fifth, the simulated user switches to a vegetarian meal and raises the cap to ₹500. All five revised requests completed after confirmation. These new choices do not change the original strict scores.

All **16 integration test groups passed**, covering real MCP schemas/auth, account creation, filter/ETA checks, injection handling, diet/allergen/closed/cross-city rejection, budget/high-value approvals, checkout expiry/replay/binding, order lifecycle, multi-turn cart edits and group access scopes. Run the tests on the deployed code as well.

## Feature status

| Requirement | Status |
|---|---|
| M1 signup/login/profile, per-user cart/order | Implemented + integration tested |
| M2 filters, menus, carts, simulated lifecycle, closed rules | Implemented + integration tested |
| M3 Streamable HTTP, eight typed tools, per-user auth, one-time confirmation | Implemented + tested with official independent MCP SDK |
| M4 chat, multi-turn edits, ambiguity and checkout consent | Implemented + end-to-end eval and tests |
| M5 backend hard safety | Implemented + integration tested |
| M6 reproducible 40-intent eval | Results committed in results/eval.json |
| G1 trace and streaming | SSE trace/text in web UI; HTTP stream verified |
| G2 preference memory | “My usual” reads past order, revalidates each dish |
| G3 live tracking | authenticated order SSE |
| Bonus group order | scoped private links, expiry, revoke, safe shared-cart adds (API tested) |
| Bonus voice | browser Web Speech API input + optional spoken replies; needs supported browser |
| Bonus Hinglish | basic terms like haan, bina, teekha, jaldi, se kam; not comprehensive |
| Bonus time-of-day | contextual meal suggestion in IST |
| Public repo / deployed live link | [GitHub](https://github.com/deepakm0003/Twiggy-Genie) / [Live app](https://twiggy-genie-zko8.onrender.com) |

The web app was opened in a desktop cloud browser. The Spicy & quick suggestion produced a ₹272 cart and a 22-minute ETA through four MCP calls. Testing stopped at confirmation. Mobile, voice and the final hosted service still need verification.

## Windows quick start

Close older local Genie processes. Extract the project and double-click **Start Genie.cmd** in the folder containing run.py. The launcher creates a local Python environment and stores the database under %LOCALAPPDATA%\TwiggyGenie. It requires Python 3.11+ and internet access for the first setup. Keep the console open while using Genie. Ctrl+C stops it.

## Deployment

Run as **one Python process/instance** with an HTTPS reverse proxy and a persistent SQLite volume (SQLite WAL requires a local writable filesystem). The repository includes a Dockerfile, health check, Render Blueprint for a free web service, and GitHub Actions integration tests. The free service has no persistent disk: it sleeps after 15 minutes without traffic, takes about a minute to wake, and loses accounts, carts and orders on each restart, redeploy or sleep. The dataset is unaffected. For always-on hosting with saved data, use a paid instance with a disk and set `DATABASE_PATH` to a file on it.

### Docker

```bash
docker build -t twiggy-genie .
docker volume create twiggy-data
docker run --rm -p 8000:8000 \
  -v twiggy-data:/data \
  -e PUBLIC_URL=http://localhost:8000 \
  twiggy-genie
```

Render supplies the public origin through `RENDER_EXTERNAL_URL`. For a custom domain or another host, set `PUBLIC_URL` to the public HTTPS origin. The MCP transport validates Host against this public origin and loopback. Use the platform-assigned PORT; internal MCP defaults to the service's loopback port. Never expose the database volume or secret environment variables.

### Public repo + hosted service

1. Use [deepakm0003/Twiggy-Genie](https://github.com/deepakm0003/Twiggy-Genie). The repository root should contain render.yaml, requirements.txt and run.py.
2. In Render, select New → Blueprint and connect this repository. The Blueprint requests one free instance without a disk. It serves the web interface, commerce API and MCP on one HTTPS origin.
3. Verify /health first. The default deployment runs offline. To enable Groq, add LLM_API_KEY as a secret in the Render service environment. The Blueprint selects openai/gpt-oss-20b. Verify model availability and update the token prices for your account. Eligible search messages are then sent to Groq. Never place the key in Git, the frontend or a screenshot. Remove it to return to offline mode.
4. Open the public URL in a private browser window. Test sign-up, order preview, quantity changes, confirmation, tracking and a group invitation. On the free plan, test accounts and orders disappear after a restart or sleep.
5. From the project directory, run the commands below after replacing HOST with your Render hostname. The tests create simulated users and orders. Check the planner fields for llm, fallback or offline when comparing deployments.

```bash
python scripts/mcp_smoke.py --url https://HOST
python scripts/evaluate.py --url https://HOST --output results/local-hosted.json
```

6. Check that the public repository and live service are accessible before providing their URLs in the Round 2 form. Keep the service available through 31 January.

See [ARCHITECTURE.md](ARCHITECTURE.md) for component diagram, storage, checkout state, security tradeoffs and walkthrough Q&A.

## Regression demo

Use a fresh Bengaluru vegetarian profile with a ₹500 budget and no allergies. Clear the cart between examples.

| Message | Expected response |
|---|---|
| Order a pizza under ₹400 | Ask for a supported dish, leave the cart unchanged |
| Order a masala dosa and a lemon rice | Preview both dishes for ₹500 |
| Order a masala dosa and a lemon rice under ₹499 | Explain the minimum and leave the cart unchanged |
| Order masala dosa, 150 rupees max | Offer options without adding an expensive dosa |
| Order something spicy under ₹300, then send “make it less spicy” separately | Replace the item with a mild option within the original cap |

## AI usage log

- ChatGPT also helped implement and test multi-item cart updates, budget parsing, unavailable-item handling, follow-up edits, and synthetic regression testing. This release uses the offline planner for the reported results. No model was fine-tuned.
- ChatGPT assisted with code scaffolding, the FastAPI/SQLite data model, MCP SDK integration, browser frontend, bounded planner, guardrail rules, test scripts, documentation and review.
- AI-generated implementation was executed against the official dataset and tested locally; numerical eval results come from actual scripts, not estimates.
- The submitter should read, understand, reproduce, adapt and personally test every component before asserting the competition's ownership/understanding declaration. Record any subsequent model/tool assistance and changes here.
