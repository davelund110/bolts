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
  the start (open question 1).

## Where the code is today

- **Lightning Fork** (`paulscode/lightning-fork` `blake2b`): has upstream
  lnd's Gossip V2 groundwork (the `lnwire` messages, `validateChannelAnn2`,
  graph database migration `000009_graph_v2`), but the gossiper processes no
  v2 messages. `validateChannelAnn2` already aggregates a list of keys, so
  reading lists is a small change there.
- **privkeyio's Core Lightning** (`privkeyio/lightning` `blake2b-unified`):
  no Gossip V2 code.

## Open questions

1. **More than two owners from the first version?** René's view, and this
   note's: yes. Turning it on later would split the network into nodes that
   understand shared outputs and nodes that do not. The cost is that
   pathfinding has to handle them from the start.
2. **Capacity.** If every owner may advertise up to the output's capacity,
   the total can exceed what is locked. Require the owners' maximums to add
   up to no more than the capacity, or leave pathfinders to treat it as
   shared?
3. **Graph model.** Should a receiver treat a shared output as one edge with
   many ends, or as pairs of owners with a shared limit?
4. **Expiry.** Some shared outputs have a deadline (an Ark round expires).
   Should the announcement say so?
5. **Script paths.** Should a verifier be able to tell that an output has no
   script path? If the announcement leaves out `merkle_root_hash`, it can
   check that the output key is the internal key tweaked with no script
   tree (as in BIP 86).
6. **The tag string** for `MsgHash`.
7. **How long BOLT 7 gossip stays** during the move to V2.
8. **Update rate.** An output with many owners has one `channel_update_2`
   stream per owner, and owners may update often as liquidity moves inside
   it. Nodes rate-limit updates per channel. Should the limit apply per
   owner (`scid_endpoint`) or per output, and with what budget?
9. **Linked owners.** Announcing every owner of an output shows publicly
   that they share it. Is that an accepted cost of announcing, or should
   owners be able to announce only part of the list?
10. **An owner going offline.** The output stays on chain, but what its
    owners do together inside it (such as moving liquidity) stops. Is an
    owner's own `channel_update_2` disabling its end enough, or should the
    announcement be able to say that the output as a whole is stale?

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
