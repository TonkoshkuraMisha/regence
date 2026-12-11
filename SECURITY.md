# Security policy

Regence is a chess site (https://regence.club) and this repository is its source. We welcome reports of security
problems and handle them privately until a fix is out.

## Reporting a vulnerability

Report privately through GitHub: **[Report a vulnerability](https://github.com/TonkoshkuraMisha/regence/security/advisories/new)**
(the "Security" tab of this repository). Please do not open a public issue, pull request or discussion for a security
problem.

Include what you can of:

- what the problem is and what an attacker could do with it;
- the steps or a proof of concept to reproduce it (a request, a page, an account setting);
- the version or the date you saw it, and whether it is on the live site or only in the code.

English or Ukrainian are both fine.

## What happens next

- We acknowledge the report within **3 working days**.
- We confirm or rule out the problem and tell you our assessment within **10 working days**.
- We fix a confirmed problem as fast as its severity needs - a problem that exposes players' data or accounts first -
  and tell you when the fix is live. We credit you in the release notes unless you ask us not to.
- We publish an advisory after the fix when players should know about it.

There is no paid bug bounty.

## Scope

In scope: the site https://regence.club, its API (`/api/v1`) and WebSocket, and the code in this repository.

Out of scope: reports from automated scanners without a demonstrated impact, missing security headers without an
exploit, denial of service by volume, social engineering of the team or players, and problems in third-party services
we use (report those to their owners).

## Testing rules

Test only against your own accounts. Do not access, change or delete other players' data, do not degrade the service
for others, and stop and report as soon as you reach data that is not yours. Research done in good faith within these
rules will not be pursued.

## Supported versions

Only the latest release on the `master` branch, which is what the live site runs, receives security fixes.
