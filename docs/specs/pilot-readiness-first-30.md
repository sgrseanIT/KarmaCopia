# Spec: pilot readiness for the first 30 households

Covers four of the prerequisites in `docs/funding-plan-2026.md` section 3.4: households,
invite-only sign-up with recorded acceptance of the terms, redemption recording, and a
separate pilot instance.

## Problem Statement

Karmacopia is about to open to thirty real households in Erie, Colorado, drawn from one
school's pickup line. The app today is an investor demo, and four things about it make it
unusable for that pilot:

- The pilot's numbers are per household (match rate, giver share, and above all
  redemptions per household per month), but the app only knows individual Karmacopians.
  Two parents in one home count as two members, and one could "share" with the other.
- Anyone on the internet can sign up, enter an Erie zip code and see the Karma Board. No
  one is asked to accept terms, a privacy policy or a food-sharing safety notice, although
  neighbour-to-neighbour gifts have no liability shield.
- A Karmacopian can hold a Coupon in Promotions but nothing records that it was used at
  the shop. The pilot partner is being asked for a letter promising to pay per redemption,
  and the business model turns on a number the app cannot produce.
- The only running instance is the investor demo: one-tap demo login, fictional Alameda
  sellers and coupons, and a nightly job that deletes and recreates the demo neighbours.
  Real families cannot be put there, and investors still need the demo.

## Solution

- Every Karmacopian belongs to a **Household**. A new sign-up starts a Household; a
  partner or housemate joins it through a household link. Karma stays personal. Members of
  one Household cannot claim each other's Shares or offer on each other's Requests.
- In **pilot mode**, sign-up needs an **Invite**: one the founder created for a group
  (for example, the pickup line), a Karmacopian's own invite link, or a household link.
  Sign-up shows the Terms of Service, Privacy Policy and Food-Sharing Safety Notice and
  records the version accepted. When the documents change, members accept again before
  carrying on.
- A held Coupon gets a **Use at the shop** screen. The Karmacopian shows it at the till,
  the shop's staff enter the shop's **till code**, and the Coupon is marked redeemed with
  the time. Redemptions are limited to one per Household per Coupon.
- A **pilot instance** runs beside the demo on the same server, with its own database,
  media, hostname and settings: pilot mode on, demo login off, no demo data, no reseed.
  The demo at www.karmacopia.app is unchanged.

## User Stories

Households

1. As a Karmacopian, I want my account to belong to a Household from sign-up, so that I do not have to set anything up before using the Karma Board.
2. As a Karmacopian, I want a household link in Settings that I can send to my partner, so that we are counted as one home.
3. As a partner, I want to sign up through a household link and land in the same Household, so that I do not have to find and join it afterwards.
4. As a Karmacopian, I want to see who is in my Household in Settings, so that I know the link went to the right person.
5. As a Karmacopian, I want my Karma score to stay my own, so that joining a Household does not change what I have earned.
6. As a Karmacopian, I want the app to stop me taking my own Household's Share with a clear sentence, so that I understand why "Take it" is not offered.
7. As a Karmacopian, I want the app to stop me offering on a Request from my own Household, so that we do not earn Karma by passing food across the kitchen.
8. As a Karmacopian, I want my Household's Shares to still appear on my Board marked as ours, so that I can see what my home has posted.
9. As the founder, I want every existing account to get a Household of its own when this ships, so that nothing breaks for accounts created before it.
10. As the founder, I want to move a member between Households in the admin, so that I can fix a family that signed up separately.
11. As the founder, I want a Household to be capped at a small number of members, so that a household link cannot be used as an open invite.
12. As the founder, I want every per-household figure to be computable from the data, so that the pilot read-out counts homes, not logins.

Invite-only sign-up

13. As the founder, I want to create an Invite with a label, a maximum number of uses and an optional expiry, so that I can hand one link to the pickup-line families and know how far it spread.
14. As the founder, I want to switch an Invite off, so that a link that leaked stops working.
15. As the founder, I want to see which Invite each Household came through, so that I can tell the first ten families from the twenty I did not know.
16. As a Karmacopian, I want a personal invite link with a limited number of uses, so that I can bring in a neighbour by word of mouth.
17. As a Karmacopian, I want to still earn the invite Karma when someone I invited finishes Setup, so that inviting stays rewarded.
18. As an invited parent, I want the sign-up page to say who invited me or which group the Invite is for, so that I trust the link.
19. As a visitor without an Invite, I want the sign-up page to tell me the pilot is invite-only and how to reach the founder, so that I am not left at a dead end.
20. As a visitor with an expired, used-up or switched-off Invite, I want a plain explanation, so that I can ask for a new one.
21. As the founder, I want sign-up without a valid Invite to be refused on the server and not only hidden in the page, so that the board stays closed.
22. As the founder, I want the demo instance to keep open sign-up, so that an investor can still create an account there.

Terms, privacy and safety

23. As a visitor, I want to read the Terms of Service, the Privacy Policy and the Food-Sharing Safety Notice without signing in, so that I can decide before giving my details.
24. As a new Karmacopian, I want one clear tick box at sign-up that links to all three documents, so that I know what I am agreeing to.
25. As a new Karmacopian, I want sign-up to refuse to continue until I tick it, so that I cannot join by accident without agreeing.
26. As the founder, I want each acceptance stored with the member, the document version and the time, so that I can show who agreed to what.
27. As the founder, I want to raise the document version when counsel changes the wording, so that existing members are asked again.
28. As a Karmacopian, I want to be shown what changed and asked to accept the next time I open the app, so that I am not agreeing to something unseen.
29. As a Karmacopian who has not accepted the current version, I want to still be able to read the documents and sign out, so that I am not trapped.
30. As a Karmacopian, I want links to the three documents from Settings and the drawer, so that I can find them later.
31. As the founder, I want the safety notice to state the pilot food rule, so that every member has seen it before sharing.

Redemptions

32. As a Karmacopian, I want a "Use at the shop" button on a Coupon I hold, so that I know how to use it.
33. As a Karmacopian, I want the screen to show the shop, the offer, the code and when it expires in large type, so that the person at the till can read it.
34. As shop staff, I want to enter our till code on the customer's phone, so that the offer is marked used in front of me.
35. As shop staff, I want a clear "Redeemed" confirmation with the time, so that I know not to honour it twice.
36. As a Karmacopian, I want a wrong till code to give a clear message and let us try again, so that a typo does not lose the offer.
37. As the pilot partner, I want repeated wrong codes to be slowed down, so that the code cannot be guessed.
38. As the pilot partner, I want each Household to redeem a given offer once, so that two parents cannot use it twice.
39. As a Karmacopian, I want to be told when someone in my Household has already used an offer, so that I am not turned away at the till.
40. As a Karmacopian, I want a used Coupon to stay in Promotions marked "Used" with the date, so that I have a record.
41. As a Karmacopian, I want an expired or withdrawn Coupon to say so and not offer redemption, so that I do not try it at the shop.
42. As the founder, I want to set and change a Coupon's till code in the admin, so that I can give each partner its own.
43. As the founder, I want to filter held Coupons by redeemed and by partner in the admin, so that I can count redemptions before the metrics view exists.
44. As the founder, I want to issue next month's offer as a new Coupon, so that a Household can redeem the partner's offer again each month.

Pilot instance

45. As the founder, I want the pilot to run on its own database and media folder, so that demo data and pilot data never mix.
46. As the founder, I want the pilot on its own hostname, so that families and investors use different addresses.
47. As the founder, I want one setting that puts an instance in pilot mode, so that I cannot forget one of several switches.
48. As the founder, I want an instance to refuse to start with pilot mode and demo login both on, so that a passwordless login can never exist beside real accounts.
49. As the founder, I want the demo seeding command to refuse to run in pilot mode, so that the nightly reseed can never touch pilot data by mistake.
50. As the founder, I want to load the food catalog and the Setup staples without creating demo neighbours, so that a new pilot member gets the Setup checklist.
51. As a pilot family, I want the address to open on a sign-in page, not the investor homepage, so that the first screen is for me.
52. As a pilot family, I want no fictional sellers or coupons anywhere, so that everything I see is real.
53. As a pilot family, I want Local Sellers left out of the menu while it has nothing real in it, so that I do not open an empty page.
54. As the founder, I want to deploy to the demo and to the pilot separately with the same script, so that I can try a change on the demo first.
55. As an investor, I want www.karmacopia.app to behave exactly as it does today, so that the demo link in the deck still works.

## Implementation Decisions

Households

- New `Household` model: an optional name, a join code and a created time. `Profile` gets
  a required link to a Household. A data migration gives every existing user a Household
  of their own.
- A Household is created at sign-up unless the Invite used is a household Invite, in
  which case the new member joins that Household.
- Member cap: 6, as a setting.
- Karma is unchanged: the `KarmaEvent` ledger stays per user.
- `claim_share` and the offer-on-request service raise `ShareError` when the two users
  share a Household. The Board marks same-Household Shares as "ours" and offers no
  "Take it".
- Leaving or merging Households is done in the Django admin only.
- The demo seed puts each demo neighbour in a separate Household.

Invites and pilot mode gating

- New `Invite` model: code, label, kind (`new household` or `join household`), created
  by, the Household for join Invites, maximum uses, use count, optional expiry, active
  flag. The Household records the Invite it came through.
- Each Karmacopian has one personal Invite, created on first view, with a default of
  5 uses (a setting). It replaces the present `?ref=<username>` link as the thing shared
  from Karma Network. The Invite's creator becomes `invited_by`, so the existing +5
  reward after Setup applies unchanged. Old `ref` links keep working where sign-up is
  open.
- The household link in Settings is a join Invite for that Household, limited by the
  member cap.
- Sign-up accepts an `invite` parameter. In pilot mode a valid Invite is required and
  the check is made in the form's validation, so a direct POST is refused too. Outside
  pilot mode an Invite is optional.
- Use counts are incremented in the same transaction as the account creation.
- No waitlist. A visitor without an Invite sees the invite-only message and the founder
  contact address.

Terms acceptance

- Three public pages: Terms of Service, Privacy Policy, Food-Sharing Safety Notice. Their
  text is a placeholder until counsel supplies it (funding plan 3.1); this spec builds
  the pages and the plumbing.
- One version string for the set, as a setting.
- New `TermsAcceptance` model: user, version, accepted time. No IP address is stored.
- Sign-up has one required tick box covering all three and confirming the member is 18
  or older. Acceptance is recorded at account creation.
- A middleware sends a signed-in user without an acceptance of the current version to an
  acceptance page. The three document pages, sign-out, static files and the admin are
  exempt.
- Acceptance is required on every instance, not only in pilot mode. The demo seed
  records acceptance for the demo neighbours.

Redemptions

- `Coupon` gets a till code (blank allowed) and a one-per-household flag, default on.
- New service `redeem_coupon(user_coupon, till_code)`, the only place that sets
  `redeemed_at`. It raises a coupon error when the Coupon is already redeemed, expired
  or inactive, when the till code is wrong, or when another member of the Household has
  redeemed the same Coupon and the flag is on.
- A Coupon with a blank till code is redeemed by the member's own confirmation. Pilot
  partner offers always carry a till code.
- Till codes are compared case-insensitively. Attempts are rate-limited per user with
  the existing throttle.
- New screens: "Use at the shop" for a held Coupon, and the redeemed confirmation.
  Promotions shows held Coupons as usable, used (with the date) or expired.
- Recurring offers are new `Coupon` rows issued per period. There is no recurrence
  engine.
- Redemption awards no Karma.
- Admin: till code and flag editable on Coupon; held Coupons filterable by redeemed
  state and partner.

Pilot instance

- One setting, pilot mode, read from the environment. It requires an Invite at sign-up,
  serves the sign-in page at the root in place of the investor homepage, and leaves a
  drawer item out when it has no active rows (Local Sellers, and Food Banks until a real
  one is entered).
- Settings refuse to load when pilot mode and demo login are both on.
- `seed_demo` exits with an error in pilot mode.
- The food catalog and Setup staples move out of `seed_demo` into their own command,
  which `seed_demo` calls. The pilot instance runs only that command.
- The deploy scripts and systemd unit take an instance name. Each instance has its own
  environment file, database, media folder, port and service. The reseed timer is
  installed for the demo instance only.
- Both instances run on the existing server behind the existing tunnel, each with its
  own hostname registered through the existing host script. The pilot hostname is the
  founder's choice and waits on the trademark opinion.

## Testing Decisions

- A good test here drives the app the way a member or the founder would and checks what
  they can observe: the response, the redirect, the message shown, and the rows that
  exist afterwards. It does not assert on private helpers, template structure or query
  shape.
- Two existing seams are used and no new one is added.
  - **Views through the Django test client**: invite-gated sign-up in and out of pilot
    mode (including a direct POST with no Invite), terms tick box and the re-acceptance
    redirect, household link sign-up, the redemption screens, the pilot-mode root page
    and drawer. Prior art: `test_signup_creates_profile_and_goes_to_setup`,
    `test_invite_link_rewards_inviter_after_setup`,
    `test_promotions_claim_respects_karma`, and `test_demo_login_only_when_enabled` for
    toggling behaviour with the `settings` fixture.
  - **Service functions called directly**: same-Household claim and offer guards,
    `redeem_coupon` and each of its refusals, Invite use counting and the member cap.
    Prior art: `test_full_share_loop_awards_karma`, `test_request_guards`.
- Management commands are tested by calling them, as
  `test_ensure_admin_creates_admin_and_demotes_demo_users` does: the catalog command
  creates the staples and no users; `seed_demo` refuses in pilot mode.
- The settings guard (pilot mode with demo login) is tested at the function that
  performs the check.
- The data migration is covered by a test that every pre-existing user ends with exactly
  one Household.
- Rate limiting on till-code attempts follows `test_signup_is_rate_limited`.
- Deploy scripts and systemd units are not unit-tested. They are checked once by hand:
  bring up the pilot instance, confirm the demo is unchanged, confirm the reseed timer
  does not exist for the pilot.

## Out of Scope

- Email delivery, notifications and password reset.
- Enforcing the pilot food rule in the share form.
- Backups and a tested restore.
- The admin metrics view. This spec only makes its inputs recordable.
- The pilot partner's actual offer and the legal text of the three documents.
- Everything tagged [300] in the funding plan: schools or groups on a member, real
  location, partner invoices, the per-redemption school donation, query performance,
  moderation alerts, hosting.
- A waitlist, self-service leaving or merging of Households, and partner-facing
  accounts or dashboards.
- Any change to Karma rules.

## Further Notes

- Three points need counsel's view in the lawyer hour already planned: whether the
  18-or-older confirmation and a single tick box are sufficient, whether the acceptance
  record needs more than user, version and time, and the wording of the safety notice.
- The till code is a deliberate choice over member self-reporting. The partner's letter
  promises payment per redemption, so the count has to be one the shop took part in.
- Order of work: Households first, since Invites and redemptions both depend on them;
  then Invites and terms; then redemptions; the pilot instance can proceed in parallel.
- A rename after the trademark opinion would change hostnames and document text, not
  this design.
