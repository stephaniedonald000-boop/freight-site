# Freight site

Marketing site, quote form, shipment tracking and an admin area. Python 3.9+ only, no installs.

## Run
    ADMIN_PASSWORD='choose-a-long-password' COMPANY_NAME='Your Company' PHONE='(555) 000-0000' EMAIL='you@example.com' python3 server.py

- Site: http://localhost:8000
- Admin: http://localhost:8000/admin

Shipment tracking starts at the waybill creation time and shows an estimated delivery window 18–25 days later. New shipments default to Guangzhou, China → Los Angeles, United States of America; edit either route in the admin form when needed. Tracking events show only updates actually posted by an admin.

## Settings (environment variables)
- ADMIN_PASSWORD (required for admin), COMPANY_NAME, PHONE, EMAIL, ADDRESS
- NOTIFY_TO (defaults to the support email below), SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, SMTP_FROM: quote notifications and customer emails
- BASE_URL: public site URL, required for customer invoice and receipt/tracking email links
- PAYMENT_EMAIL: customer payment-confirmation/support email (defaults to EMAIL, then freightlogisticssupport@gmail.com)
- PAYMENT_INSTRUCTIONS: optional invoice instructions; default tells customers to request wire/check details by email (do not put bank credentials in source code)
- PORT (default 8000), DB_PATH (default ./data.db), SECURE_COOKIE=1 (set when serving over HTTPS)

## Deploy
Run it on any VPS behind HTTPS (Caddy or nginx as a reverse proxy) and set SECURE_COOKIE=1. Back up data.db.

## Payments, receipt and waybill
An admin can create a shipment from a quote request, then email its private invoice (/invoice/<token>) to the customer. Invoices include configured wire/check instructions; customers send payment confirmation to the support email for manual review.
After confirming cleared funds, use "Confirm & record payment" in the admin. This creates the payment record; then "Email receipt & tracking" sends the customer a printable receipt/waybill link and a tracking link. The authenticated admin can print the three-copy waybill from a shipment record at any time. Configure SMTP_HOST, SMTP_FROM (or SMTP_USER), and BASE_URL before sending customer emails.
Each shipment also keeps a private documents link (/docs/<token>) and a customer payment link (/pay/<token>). Online payments are optional:
- Online: set STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET and BASE_URL (your public https address). In Stripe, add a webhook to BASE_URL/api/stripe-webhook for checkout.session.completed and checkout.session.async_payment_succeeded, and enable ACH in Stripe settings.
- Stripe Checkout displays payment methods enabled in the Stripe Dashboard that are eligible for your account and the customer. Enable Cash App Pay in Dashboard after Stripe confirms your freight business is eligible.
- Manually: use "Confirm & record payment" in the admin for cleared wire/check payments.
Carrier name, carrier reference and every waybill field are typed in by you from real bookings.
