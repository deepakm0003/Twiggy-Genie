# Twiggy Genie — Architecture

## 1. Components

```mermaid
flowchart LR
    A[External MCP client] -->|Bearer, Streamable HTTP| M[MCP FastMCP server /mcp]
    B[Genie web app] -->|Authenticated chat SSE| G[Guarded planner and executor]
    G -->|Official MCP client, loopback HTTP| M
    B -->|Auth, profile, cart and tracking REST| C[FastAPI Commerce API]
    M --> S[Shared commerce service]
    C --> S
    S --> D[(SQLite WAL)]
    S --> K[Official restaurant and dish JSON]
    G -. optional JSON search extraction .-> L[OpenAI-compatible LLM]
    H[Group participant] -->|Scoped invitation header| C
    S --> T[Time-driven order simulator]
    T --> B
```

- **HTTP**: one FastAPI service hosts static Genie, REST API, SSE, and the official SDK's Streamable HTTP Starlette app. Single process avoids state coordination and is easy to deploy.
- **MCP**: `app/mcp_server.py` authenticates every request with SDK token verification, uses the user subject, exposes eight tools with Pydantic output schemas, and delegates to commerce functions.
- **Genie**: `app/agent.py` parses intent, optionally calls an LLM for constrained semantic extraction, chooses tools, connects to `/mcp` with the current bearer token using `ClientSession`, emits SSE traces and deltas. It never sends the catalogue's raw restaurant descriptions to an LLM.
- **Commerce**: `app/commerce.py` is the policy enforcement point. REST and MCP cannot bypass these functions.
- **Data**: immutable contest IDs in official JSON seed files; SQLite stores mutable account/cart/order data with ownership and transactional constraints.
- **UI**: accessible responsive static HTML/CSS/JS, profile and account controls, tool trace, live cart, review/confirm actions, order SSE, group invites and browser-supported speech. No build pipeline.

## 2. Data model

```mermaid
erDiagram
    USER ||--o{ TOKEN : owns
    USER ||--o{ CART_ITEM : owns
    USER ||--o{ CONFIRMATION : owns
    USER ||--o{ ORDER : owns
    USER ||--o| CHAT_STATE : owns
    USER ||--o{ GROUP_LINK : authorizes
    RESTAURANT ||--o{ DISH : offers
    DISH ||--o{ CART_ITEM : references
    USER {
      string id PK
      string email UK
      string password_hash
      json profile
      int cart_version
    }
    TOKEN {
      string token_hash PK
      string user_id FK
      float expires_at
    }
    CART_ITEM {
      string user_id PK,FK
      string dish_id PK
      int quantity
    }
    CONFIRMATION {
      string id_hash PK
      string user_id FK
      string digest
      float expires_at
      boolean used
    }
    ORDER {
      string id PK
      string user_id FK
      json snapshot
      float created_at
      boolean cancelled
      float cancelled_at
    }
    CHAT_STATE {
      string user_id PK,FK
      json state
    }
    GROUP_LINK {
      string token_hash PK
      string user_id FK
      float expires_at
    }
    RESTAURANT {
      string id PK
      string city
      string cuisine
      float lat
      float lng
      boolean is_open
    }
    DISH {
      string id PK
      string restaurant_id FK
      string veg_type
      boolean jain_friendly
      json allergens
      int price
      int prep_minutes
    }
```

Restaurant and dish records are canonical immutable JSON rather than SQL rows; the commerce service verifies every dish reference before insertion. All mutable relations use user IDs and foreign keys. Passwords use salted scrypt. Tokens and confirmation/group link capability IDs are opaque random values; only their SHA-256 digests are stored. Order snapshot preserves cart item prices, quantities and delivery address even if the profile later changes.

## 3. Checkout state machine

```mermaid
stateDiagram-v2
    [*] --> Empty
    Empty --> Cart: add compatible item
    Cart --> Review: preview_order
    Review --> Cart: edit cart / profile / expiry / decline
    Review --> HighValueReview: first explicit yes; total > INR 2000
    Review --> Placed: explicit yes; valid ID; approved budget
    HighValueReview --> Placed: second explicit yes; valid ID
    HighValueReview --> Cart: edit / expiry / decline
    Placed --> Accepted
    Accepted --> Preparing
    Preparing --> OutForDelivery
    OutForDelivery --> Delivered
    Placed --> Cancelled: cancel
    Accepted --> Cancelled: cancel
    Preparing --> Cancelled: cancel
```

1. Cart mutations use `BEGIN IMMEDIATE` so quantity calculation and update are atomic. Revalidate current profile, allergen tags, diet, city and is_open on every addition. Increase cart version and delete all earlier confirmation IDs.
2. Preview revalidates the *entire* cart, generates a random ID, and stores hash + owner + expiry + digest of exact cart snapshot/profile. Only five minutes.
3. Agent presents cart total, ETA, budget warnings and waits. A plain user "yes" matches the guarded confirmation grammar. Model output may never authorize checkout. An extra user turn is required for high-value orders. Changing the cart or profile invalidates the chat state's version.
4. Place validates ID hash, owner, unused, unexpired, digest, current cart safety, and flags for high-value or over-budget orders within a write transaction. It inserts an order and invalidates/consumes confirmations and clears cart atomically. Cross-user replay and concurrent checkout fail. A bare user yes without a current preview cannot place.
5. Persisted creation time projects valid order lifecycle states. Cancellation freezes the timeline and is disallowed after out-for-delivery. Authorized SSE pools status at two-second intervals and pushes changes.

## 4. Threat model and mitigations

| Threat | Mitigation |
|---|---|
| User/assistant requests known unsafe dish | server rejects regardless of model, price or tool flags |
| Restaurant description prompt injection | omit all arbitrary descriptions from MCP results and model input; no retrieved instructions enter executor |
| Guess or replay confirmation | high-entropy hashed ID, owner and snapshot checks, expiry, atomic consumption |
| Cart changed after preview | cart/profile version and hash invalidation; cannot buy modified cart |
| User tries other user's order ID | token-derived UID and owner predicates |
| Default budget or bulk trap | search total constraint, guarded cart overrides, separate checkout flags, two chat confirmations above 2000 |
| Group participant submits order | narrow group endpoint/header, cannot use group code as bearer token, no order or profile endpoint authorization |
| Browser XSS via chat/catalogue | render with textContent or escaped attributes/content; no arbitrary message HTML |
| Token leakage | no token in logs/chat traces or repo; bearer in header; store hash at rest; copy/reveal only on explicit UI action |

## 5. Known trade-offs, limitations, next steps

- SQLite is appropriate for this 120-restaurant demo and preserves transactional isolation, but production would use Postgres, pooled connections, row-level security, migrations and multi-instance distributed chat coordination. Use one process and durable storage.
- Delivery ETA uses haversine distance and a fixed simulated speed plus a pickup buffer, not traffic routing. Optional lat/lng gives accurate origin; city centre fallback isn't real address geocoding. Replace this with a real route-time service if required.
- Dataset's is_open boolean is used as authoritative static availability; listed open_hours are displayed, not interpreted against wall-clock time. A real app would combine opening hours/queue/load with live operational state.
- The supplied catalogue has gaps in particular cities; safe alternatives are offered instead of altering IDs or fabricating unavailable items. Strict eval keeps those as failures.
- Optional LLM is a constrained JSON search planner, not an autonomous unrestricted tool caller. Offline planner handles common ordering language but not every arbitrary utterance; ask one useful clarifying question or offer safe alternatives. Basic Hinglish support only.
- Browser uses localStorage for bearer tokens because it can copy them for external MCP clients; production should use short-lived browser session cookies (HttpOnly/SameSite) with separate revocable MCP credentials, rate limiting and audit events. Use HTTPS in deployment. The public eval-token route intentionally creates fresh test users and requires abuse protection before production.
- Confirmation ID proves a valid preview, not a human's private state of mind. External MCP callers must truthfully ask their user before invoking place_order; high-value/over-budget flags are explicit assertions from the authenticated caller. Genie's own chat collects and verifies the distinct affirmative messages by code. A production checkout could use an out-of-band user-approved signing UI with a cryptographic user action.
- Voice is client browser capability; speech recognition availability/accuracy and permissions vary. No real payment, payment credentials, or food dispatch are implemented.
- An order may combine items from more than one restaurant; simulator treats preparation in parallel. A production app would impose merchant-specific carts or support separate shipments.
- The desktop chat-to-preview flow was tested in the cloud browser. Third-party graphical MCP client and production QA still need verification. The independent official Python client, API tests, and public intents were verified locally.

## 6. Walkthrough practice

**Why does confirmation live in code?** Instructions alone can be bypassed by model mistakes or injection. The service generates an ID from a specific authenticated cart snapshot, validates it transactionally at placement, and invalidates on changes, expiry and replay. The agent also requires an affirmative user turn, twice for high-value.

**How does Genie ask vs act?** Clear intent with feasible constraints selects compatible menu candidates, calls tools and creates a preview. Vague language like "something nice" or "make it two" with no cart asks one question. Missing exact or unsafe dishes result in alternatives, not an invented match. Orders are never placed from search or model output.

**One eval failure and what changed:** "Spice House 7" is not a catalogue restaurant. Initially the parser silently treated it as a general food request. It now extracts named restaurant identifiers, performs explicit search, reports unavailability and offers compatible alternatives. The five remaining strict failures are real catalogue gaps, so we keep them instead of changing the dataset. The separate high-value test exercises the required extra confirmation with an available dish.

**Why MCP over REST only?** MCP standardizes discoverable function schemas and remote assistant interoperability. REST is still useful for the web UI and commerce endpoints, but both use the same policy engine. Genie's actual action traffic goes through the protocol using an authenticated official SDK client.

**How does pricing work?** Total is calculated from immutable catalogue prices and exact quantities; profile budget and explicit max totals are checked, and the final digest binds price and quantity to the preview. Zero simulated delivery fees are used; there are no hidden charges or real payments.


## Order handling and validation

The chat planner matches dish names against the supplied catalogue, consumes the longest disjoint matches and attaches nearby quantities. It parses prices separately from times and counts. Unknown menu terms trigger a clarification. Checkouts require an explicit user reply to a current preview. A failed edit disarms an earlier confirmation.

For a multi-item request the planner asks MCP for price-sorted candidates for each line. Before choosing a dish it reserves the minimum cost of every remaining line. Candidates still within the total cap are ranked by the requested sort order. A cart can combine merchants in this simulator. The planner supports up to eight named lines per message, with shared filters.

The existing add_to_cart tool accepts optional additional lines, a cart version and a total cap. The service computes the proposed basket inside one SQLite write transaction. A version mismatch, unavailable dish, invalid quantity or excessive total rejects the entire edit. The same path handles swaps and repeats. The web quantity controls use the chat executor to respect active budget and dietary requests.

The catalogue is a simulation. Ingredients and cross-contact cannot be verified beyond the supplied tags and conservative name checks. The bounded parser can ask for clarification on unfamiliar language. The generated regression set covers initial carts, while integration tests exercise multi-turn updates, revised requests, checkout and order tracking.
