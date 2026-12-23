# Configuration

FitCoach uses one source of truth for each setting.

## 1. Environment file (`.env`)

Use `.env` only for deployment-specific values, secrets, and credentials:

- Bot token and admin IDs
- Database URL
- App environment, log level, storage root, auto-migrate, destructive-migration approval
- Public web server URL and port
- Payment simulation flag (development only)
- Default exercise library switches

Do not add prices, card details, package contents, invoice timing, demo credits,
or upload limits to `.env`.

## 2. Database: product prices (`products` table)

All sellable prices live in `products`:

- Subscription products (`sub_monthly`, `sub_yearly`)
- Credit packages (`credits_5`, `credits_10`, `credits_15`, admin-created packages)

Both the bot and the Mini App read the same `products` rows. Changing a product
price in the admin bot or the Mini App updates the only stored price. There is
no second price copy in `app_settings` or `.env`.

Use `payment_service` functions to create, edit, list, or quote products. Do not
hard-code a price in a handler or UI component.

## 3. Database: other mutable business settings (`app_settings` table)

`app/services/settings_service.py` owns non-price settings:

- `card_number`, `card_owner`
- `invoice_minutes`
- `demo_credits`
- `max_upload_mb`

The defaults in `SettingDef` apply only when no row exists. Admin changes are
stored in `app_settings` and read by the bot, Mini App, payment service, and
upload handlers.

## 4. Rules for future development

1. Asking "what does this cost?" must read from `products`.
2. Asking "where is this configured?" for a business rule must read from
   `settings_service` or a dedicated database table.
3. Add a setting to `.env` only when it depends on the environment or is a
   secret.
4. Never copy a price into a second table, setting, or environment variable.
5. Never add sync code that writes one price to two places.
6. When adding a new business setting, document it in this file.
