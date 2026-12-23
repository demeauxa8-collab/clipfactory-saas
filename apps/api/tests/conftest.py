"""No test may reach the real Stripe: a call nobody simulated fails on a closed local port."""

import stripe

stripe.api_base = "http://127.0.0.1:9"
