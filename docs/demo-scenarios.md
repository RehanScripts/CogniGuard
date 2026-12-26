# Demo guide

Start the stack ([README](../README.md#run-it)), then choose the scripted or the manual tour.

## Scripted

```bash
make demo                                                       # all scenes
python3 gateway/scripts/demo_scenarios.py --scenario takeover   # just one
```

The script needs only Python 3 and talks to the public API like any client would. Keep the SOC
dashboard open beside it to watch the events arrive.

| Scene | What happens | What to point out |
|---|---|---|
| `genuine` | The seeded customer logs in from the known Mumbai device | `allow`, band `low`, no friction |
| `takeover` | Same password, unknown device, Tallinn, slow uneven typing | `NEW_DEVICE` and `GEO_CHANGE` among the reasons |
| `coercion` | The real customer sends ₹50,000 to a payee added 40 minutes ago | Identity is fine, the payment is not: `NEW_BENEF_HIGHVAL`, coercion question, 30-minute hold, then a cancel |
| `explain` | An analyst opens that payment | SHAP values of the fraud model |
| `replay` | A captured request is sent twice | Second copy gets `400 NONCE_INVALID` |
| `hijack` | A new customer enrols, then someone else types in the open session | Session ended, token revoked, case opened |

The location comes from an `X-Demo-Geo` header that the gateway reads only when `APP_ENV` is
`dev` or `test`.

## By hand, in the browser

1. **Create an account** at http://localhost:5173. The confirmation code is `123456`.
2. **Send ₹450** to any UPI ID such as `ravi@upi`. The balance changes at once.
3. **Send ₹45,000** to a new UPI ID. The app asks whether someone is telling you to do this,
   then puts the transfer on hold. Cancel it from the same screen.
4. **Teach it your typing.** Log out and in ten times, typing normally. Password managers and
   paste produce no rhythm to learn from.
5. **Hand over the keyboard.** Ask someone else to log in with your password. Whether they are
   challenged or blocked depends on how differently they type; see the
   [measured rates](model-evaluation.md).
6. **Look from the bank's side** at http://localhost:5174: the live feed, the explanation behind
   any row, the case that a block opened, and the policy sliders that change the next decision.

`docker compose exec gateway python -m scripts.reset_user --username <name>` forgets one account;
`make seed` puts the seeded customer back to the starting point.
