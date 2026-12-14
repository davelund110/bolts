# Taproot and shared-output gossip

*A proposal for discussion, not spec text.*

This builds on René Malmgren's proposal ([multi-node-gossip][rene]) and Elle
Mouton's Gossip V2 draft ([lightning/bolts#1059][gv2]), for the Lightning
specification in `lightning-blake2b/bolts`: Lightning on Bitcoin since its
move to BLAKE2b proof of work at block 961,640.

## The problem

Gossip here can announce only P2WSH channels with two owners.
`bolt-simple-taproot.md` says taproot channels cannot be announced, so they
are private-only. An output with more than two owners cannot be announced at
all.

## First, a prerequisite

Since the BLAKE2b activation, a new channel's `channel_type` must include
`option_unified_sigs`, and `option_unified_sigs` is not yet defined for the
simple taproot channel types ([bolts#12][bolts12]). So at present a taproot
channel cannot be opened at all.

[bolts#13][bolts13] sets out what defining it would take: MuSig2 commitment
and closing signatures over the unified digest with hash type `0x21`, a
65-byte key-path witness, the HTLC hash types BOLT 3 already uses, unified
weight tables, and test vectors. As the discussion there concludes, it
changes no message. It also gives reasons to wait, one of which is that
taproot channels cannot be announced, which is what this proposal addresses.
The two can therefore move together. Everything below depends on it.

That definition is now drafted, with an implementation and a regtest:

- Spec text and the three regenerated taproot vectors:
  [`davelund110/bolts` `taproot-unified-sigs`][tus-spec].
- lnd: [`davelund110/lightning-fork` `taproot-unified-sigs`][tus-lnd], which
  reproduces the vectors.
- Regtest: [`independent-secrets-interop/taproot`][tus-regtest], two lnd nodes
  opening, paying, and closing cooperatively and by force with HTLCs.

One more piece is outside this specification. Bitcoin Knots refuses the
justice transaction of a simple taproot channel at its default policy, since
the `to_local` revocation leaf pushes a key and drops it, so a breach goes
unpunished through Knots nodes. [bitcoinknots/bitcoin#487][knots487] lets
exactly that leaf relay within `-datacarriersize`; with it, the regtest's
breach is punished.

## The proposal

One change, in one spec PR: take upstream's Gossip V2
([lightning/bolts#1059][gv2]) as it stands, and add René's changes as a small
extension on top of it. Kept separate, the extension can follow upstream as
#1059 is finalized, rather than becoming a copy of it that drifts. It adds
three things:

- `channel_announcement_2` carries `node_ids` and `bitcoin_keys` as lists
  instead of exactly two of each.
- `channel_update_2` names its signer with `scid_endpoint` (the
  `short_channel_id` plus an index into `node_ids`), so each owner publishes
  its own routing policy.
- A `proof_type` field names how the announcement is verified, leaving room
  for other proofs later.

Every channel then uses the same standard: an ordinary taproot channel is
the case with two entries, and an output with many owners (an Ark round, a
liquidity exchange point) uses the same messages. Doing it in one go means
the network never has two kinds of channel to tell apart. Nothing deploys
Gossip V2 yet: lnd is building it (its graph database already stores v2
announcements, but its gossiper doesn't process them), so there is still
time to shape the extension alongside it.

How a shared output works inside is not part of this proposal. That is
software only its members run, and different groups can build it
differently.

## Why it matters

- **Public taproot channels.** They use less block space, and a cooperative
  close is a single key-path spend, like any other P2TR output (though an
  announced channel is known to be one).
- **Shared outputs.** Several operators can pool capital in one output,
  route through it, and prove its size and membership publicly.

k-of-n routing nodes don't depend on this change. With
`option_independent_secrets` ([bolts#17][bolts17]) and threshold ECDSA, a
k-of-n node runs on P2WSH channels, which can already be announced; a
prototype signer group runs that way with Core Lightning and lnd on regtest.
Taproot channels would make the signing simpler, since Schnorr is linear
(nested MuSig2), and a k-of-n node on them needs this change to route
publicly. Its MuSig2 nonces then need care: the node's nonce reaches the
peer before its commitment exists, so any K of its signers must be able to
complete it.

## Choices specific to this specification

| Topic | Proposal |
|---|---|
| Feature bits | Upstream's 70 to 75 become **518/519, 520/521 and 522/523**, next to `option_blake2b` and `option_unified_sigs`. Bits 256 to 267, 270/271, 512 to 517, 560 to 563, 729, 826 to 829 and 2022/2023 are taken or claimed by bLIPs, this specification or lnd; 516/517 by the splice in-flight cap ([bolts#20][bolts20]) (checked 14 Dec 2026). |
| V2 for every channel | V2 becomes the standard: new announcements use it, P2WSH channels included. BOLT 7 gossip stays for a transition period, so nodes that have not upgraded still see channels, and is dropped once Lightning Fork's and privkeyio's Core Lightning's releases both support V2. The timing is the maintainers' choice. |
| Activation height | As in BOLT 7 here: an output below the BLAKE2b activation height is never announced, and its gossip is ignored. |
| Replay | A tag of its own in `MsgHash` in place of `"lightning"`, so gossip signed for Bitcoin never verifies on Spam coin, the SHA256d chain, or the other way round. Without it, a Spam coin channel's funding transaction mined at the same position on Bitcoin would make its gossip valid here too: harmless, since payments over it fail, but avoidable at the cost of one constant. |
| Defects | Fix the two René found: the validation branch for absent `bitcoin_keys` uses `taproot_key` without requiring P2TR, and Appendix A sets `u` to 2 while listing four keys. |

## What has to be written here

Upstream left these as TODOs:

- **Sync.** `gossip_timestamp_filter` by block height, and
  `reply_channel_range` and `query_short_channel_ids` covering v2 messages.
- **Test vectors**, for two owners and for more.
- **Pathfinding for outputs with many owners**, since they are allowed from
  the start (answers 1 to 3).

And for the extension itself:

- **BOLT 4:** `next_owner_index` and the amendment to the outgoing-channel
  sentence (answer 11).
- **The whole-output disable bit** in `disable_flags` (answer 10), and the
  expiry TLV (answer 4).

## Where the code is today

- **Lightning Fork** (`paulscode/lightning-fork` `blake2b`): has upstream
  lnd's Gossip V2 groundwork (the `lnwire` messages, `validateChannelAnn2`,
  graph database migration `000009_graph_v2`), but the gossiper processes no
  v2 messages. `validateChannelAnn2` already aggregates a list of keys, so
  reading lists is a small change there.
- **privkeyio's Core Lightning** (`privkeyio/lightning` `blake2b-unified`):
  no Gossip V2 code.

## Answers

Agreed between René and this note, as proposals for the maintainers:

1. **More than two owners from the first version:** yes. Turning it on later
   would split the network into nodes that understand shared outputs and
   nodes that do not. The cost is that pathfinding has to handle them from
   the start.
2. **Capacity:** shared. Each owner advertises at most the output's
   capacity, and pathfinders treat it as shared between the owners. There is
   no rule that the owners' maximums add up to it.
3. **Graph model:** shared. The announcement describes the output once. A
   receiver that expands it into pairs of owners keeps one shared limit for
   them, so the output's liquidity is not counted twice.
4. **Expiry:** an optional, unverified TLV in `channel_announcement_2` gives
   the output's last block. Pathfinders avoid HTLCs whose `cltv_expiry` goes
   past it, and nodes may drop the announcement after it. Owners enforce it
   among themselves.
5. **Script paths** don't matter to gossip. `merkle_root_hash` is optional
   and opaque: the verifier checks the key-path aggregate of `bitcoin_keys`,
   plus the tweak, against the output. The keys are aggregated in a fixed
   order, sorted as upstream's `MuSig2.KeySort` does.
6. **Tag string:** `lightning-blake2b`.
7. **Moving off BOLT 7:** dual announcement once both implementations ship
   V2. BOLT 7 relay stops at a fixed height that the maintainers set in a
   release, at least 4,320 blocks after the second implementation ships V2.
   There is no threshold such as a share of channels already in V2: every
   node sees a different graph, so a measured threshold would switch nodes
   at different times, while a height switches them all at the same block.
   Channels announced only in BOLT 7 then become effectively private.
8. **Update rate:** per owner (`scid_endpoint`), with today's per-direction
   budget. The announcement comes once, when the output is made, and each
   owner then publishes its own policy, updated only when that policy
   changes. Liquidity is never gossiped, and owners that don't route publish
   nothing. A shared output must hold at least 40,000 sat in total, a number
   for the maintainers to tune. The 65,535-byte message limit allows about
   1,000 owners per `channel_announcement_2`; one output can therefore carry
   up to that many update streams, each rate-limited, and nodes may
   deprioritize outputs that look like spam. A minimum per owner was
   considered and left out: it is hard to calibrate, and it would keep Ark
   rounds with small per-user balances from being announced.
9. **Linked owners:** announcing every owner shows publicly that they share
   the output. That is the price of announcing; a group that wants privacy
   stays unannounced.
10. **An owner going offline:** both. Each owner can disable its own end, and
    any owner can disable the whole output with a new bit in
    `channel_update_2`'s `disable_flags`. The output counts as disabled while
    any owner's latest `channel_update_2` has the bit set, and comes back
    when that owner sends an update with it cleared. In an output where every
    payment updates one state all owners sign, this grants nothing new, since
    any owner can already halt it by going offline. Where the owners have
    two-party channels inside, they chose each other, and abuse is theirs to
    settle.
11. **Naming the next owner in the onion:** a payment names its next hop only
    by `short_channel_id` ([BOLT #4][bolt4]: "the receiving peer should
    operate the other end of this channel"), and `next_node_id` exists only
    in blinded routes, so behind a shared output the forwarding owner can't
    tell which owner is next. A new odd TLV in the hop payload,
    `next_owner_index` (`tu16`, an index into `node_ids`), names it:
    - It is odd, since only the output's owners read it, but a sender MUST
      include it when the hop goes into a shared output with more than two
      owners, and MUST omit it for two owners, where the other end is
      implied.
    - A missing, out-of-range or self index fails with
      `invalid_onion_payload`.
    - BOLT 4's sentence above needs a matching amendment.

    Presenting the output as one virtual node would avoid the TLV, but that
    node would need a key every owner can decrypt with, which is exactly the
    shared secret to avoid.

## Notes for the spec text

- The `bitcoin_keys` are aggregated for MuSig2 in a fixed order, sorted as
  upstream's `MuSig2.KeySort` does. Without a fixed order, valid outputs
  fail verification.
- The owner limit that follows from the 65,535-byte message size, about
  1,000 per `channel_announcement_2`, is stated explicitly.

## What it leaves room for

- **Liquidity exchange points**: a small group of always-online operators
  sharing one pool of liquidity.
- **Channel factories**, for example with ZmnSCPxj's *Pluggable Channel
  Factories* ([lightning/blips#56][blip56]).
- **Ark** rounds.
- **Later designs**, through `proof_type`.

Each would be its own design document.

## Order of work

1. `option_independent_secrets` ([bolts#17][bolts17] and its Core Lightning
   pull request) finishes first.
2. Taproot channels under `option_unified_sigs` are specified
   ([bolts#13][bolts13]).
3. The maintainers confirm or change the choices above.
4. One spec PR to `lightning-blake2b/bolts`.
5. Lightning Fork and privkeyio's Core Lightning implement it, with interop
   tests on a BLAKE2b regtest.

## Credits

- René Malmgren: the shared-output proposal, the two defects, and moving
  every channel to V2.
- Elle Mouton: the Gossip V2 draft.

## References

- [René Malmgren, multi-node-gossip proposal][rene]
- [Gossip V2 draft, lightning/bolts#1059][gv2]
- [`option_independent_secrets`, lightning-blake2b/bolts#17][bolts17]
- [`option_unified_sigs` is not defined for simple taproot channel types,
  lightning-blake2b/bolts#12][bolts12]
- [Defining `option_unified_sigs` for MuSig2, lightning-blake2b/bolts#13][bolts13]
- [ZmnSCPxj, *Pluggable Channel Factories*, lightning/blips#56][blip56]

[rene]: https://github.com/DarkWebDivingClub/bolts/blob/multi-node-gossip/taproot-proposal.md
[gv2]: https://github.com/lightning/bolts/pull/1059
[bolts17]: https://github.com/lightning-blake2b/bolts/pull/17
[bolts12]: https://github.com/lightning-blake2b/bolts/pull/12
[bolts13]: https://github.com/lightning-blake2b/bolts/issues/13
[bolts20]: https://github.com/lightning-blake2b/bolts/pull/20
[tus-spec]: https://github.com/davelund110/bolts/blob/taproot-unified-sigs/03-transactions.md#simple-taproot-channels
[tus-lnd]: https://github.com/davelund110/lightning-fork/tree/taproot-unified-sigs
[tus-regtest]: https://github.com/davelund110/independent-secrets-interop/tree/main/taproot
[knots487]: https://github.com/bitcoinknots/bitcoin/pull/487
[blip56]: https://github.com/lightning/blips/pull/56
[bolt4]: https://github.com/lightning/bolts/blob/master/04-onion-routing.md
