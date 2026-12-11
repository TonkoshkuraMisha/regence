# Personal data breach procedure

What to do when players' personal data may have leaked, been changed or destroyed (task 49.2; GDPR articles 33 and 34).
A breach is any security incident that touches personal data: a stolen backup or `.env`, an exposed database port, a
bug that showed one player's data to another, a lost laptop with production access, a compromised provider account
(Brevo, Sentry, Grafana Cloud, Cloudflare, the hosting panel).

**Responsible person:** the owner of the site (the controller). The controller's legal identity, address and the
supervisory authority it answers to are the owner's decision of task 49.1; until it is recorded, fill the
`[authority]` and `[controller]` places below at the time of the incident.

**The clock:** the supervisory authority is told **within 72 hours of becoming aware** of a breach that is likely to
risk players' rights; players are told **without undue delay** when the risk is high. Children's data (kid mode) and
credentials raise the risk by default.

## 1. The first hour - contain and keep the evidence

1. Write down the time you learned of it and how - this starts the 72 hours. Open the record of section 4.
2. Stop the leak: close the exposed port or bucket, revoke the leaked key at its issuer, take the bug's feature off
   (section 8i of DEPLOY.md, feature flags), or put the site into maintenance.
3. Keep the evidence before changing more: `docker compose logs --since 48h > incident-logs.txt`, the Grafana Cloud
   logs and metrics of the period, the provider's access log. Do not delete accounts, rows or logs.
4. If credentials or sessions may be known to someone else:
   - rotate the leaked secrets (DEPLOY.md section 8k), `SECRET_KEY` first;
   - sign every player out everywhere:
     `docker compose exec db psql -U <owner> -d <db> -c "UPDATE users SET token_version = token_version + 1"`, then
     `docker compose up -d` (the restart closes every socket);
   - if password hashes leaked, also require new passwords (the password reset letter) for the affected accounts.

## 2. Within 24 hours - assess

Answer, with numbers where possible:

- What data: e-mail addresses, password hashes, IP addresses, messages, games, country, kid-mode accounts, guardian
  addresses, two-step secrets (encrypted with `SECRET_KEY`), payment references.
- Whose and how many: all players, a range of accounts, children.
- How: the cause, and whether it is closed.
- The likely consequences for the players: phishing, account takeover, exposure of a child's identity or messages.

Risk is **high** (players must be told) when credentials, messages, children's data or anything that identifies a
child is involved, or when the data is already public. Risk is **unlikely** (record only, no notification) when the
data was encrypted with a key that did not leak, or was contained before anyone could read it - write down why.

## 3. Within 72 hours - notify

**The supervisory authority** ([authority]), unless the risk is unlikely. If not everything is known yet, notify what
is known and complete it later. The notice gives (article 33(3)):

```
Controller: [controller], contact: [address of the owner for this incident]
Nature of the breach: [what happened, when it started, when it was found and contained]
Categories and approximate number of people: [e.g. 1 200 players, of them 40 in kid mode]
Categories and approximate number of records: [e.g. e-mail addresses, password hashes (bcrypt)]
Likely consequences: [e.g. phishing letters to the affected addresses]
Measures taken and proposed: [contained by ..., secrets rotated, sessions revoked, players told on ...]
```

**The players**, when the risk is high: an e-mail to each affected address and a notice on the site (DEPLOY.md 8i,
the maintenance announcement). In plain words, in both languages:

English:

```
Subject: Regence: a security incident that affects your account

On [date] we found that [what happened, in one sentence]. It affected [what data] of your account.
We have [what we did: closed the gap, signed everyone out, ...].
What you should do: [e.g. choose a new password; be careful with letters that ask for it - we never do].
If you have questions, reply to this letter.
```

Ukrainian:

```
Тема: Regence: інцидент безпеки, що стосується вашого акаунта

[дата] ми виявили, що [що сталося, одним реченням]. Це торкнулося [яких даних] вашого акаунта.
Ми [що зробили: закрили вразливість, вийшли з усіх сесій...].
Що варто зробити вам: [наприклад, обрати новий пароль; остерігайтеся листів, які його просять, - ми таких не надсилаємо].
Якщо маєте питання, відповідайте на цей лист.
```

For a child's account the letter goes to the guardian's address (the account's confirmed address in kid mode).

## 4. Always - the record

Every breach is recorded, notified or not (article 33(5)), in the owner's private incident register - outside this
public repository - with: when it was found and by whom, what happened, the data and people affected, the risk
assessment and why, what was notified and when, and the measures. A breach that came from a defect also gets a
post-mortem entry and a guard test (`CLAUDE.md` 5.8, `docs/STANDARD.md` post-mortems).

## 5. Afterwards

- Close the cause and add the test that catches it.
- Review the rotation of the secrets involved and who had access.
- If a provider caused it, record it in the register of subprocessors (task 49.3).
