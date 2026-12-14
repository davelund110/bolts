#!/usr/bin/env python3
"""Generate the Gossip V2 test vectors (bolt07/gossip-v2-test.json).

Usage: tools/gossip-v2-vectors.py > bolt07/gossip-v2-test.json

The script carries its own secp256k1, BIP 340 and BIP 327 (MuSig2) code, so it
needs nothing outside the Python standard library. Keys and nonces are derived
from fixed labels, so every run gives the same output.
"""

import hashlib
import json
import sys

# --- secp256k1, BIP 340 and the parts of BIP 327 (MuSig2) used here ---------

p = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
n = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
G = (0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
     0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8)


def tagged_hash(tag, msg):
    th = hashlib.sha256(tag.encode()).digest()
    return hashlib.sha256(th + th + msg).digest()


def point_add(P1, P2):
    if P1 is None:
        return P2
    if P2 is None:
        return P1
    if P1[0] == P2[0] and P1[1] != P2[1]:
        return None
    if P1 == P2:
        lam = (3 * P1[0] * P1[0] * pow(2 * P1[1], p - 2, p)) % p
    else:
        lam = ((P2[1] - P1[1]) * pow(P2[0] - P1[0], p - 2, p)) % p
    x3 = (lam * lam - P1[0] - P2[0]) % p
    return (x3, (lam * (P1[0] - x3) - P1[1]) % p)


def point_mul(P, k):
    R = None
    for i in range(256):
        if (k >> i) & 1:
            R = point_add(R, P)
        P = point_add(P, P)
    return R


def int_from_bytes(b):
    return int.from_bytes(b, "big")


def bytes_from_int(x):
    return x.to_bytes(32, "big")


def has_even_y(P):
    return P[1] % 2 == 0


def xbytes(P):
    return bytes_from_int(P[0])


def cbytes(P):
    return (b"\x02" if has_even_y(P) else b"\x03") + xbytes(P)


def cbytes_ext(P):
    return bytes(33) if P is None else cbytes(P)


def lift_x(b):
    x = int_from_bytes(b)
    if x >= p:
        return None
    y_sq = (pow(x, 3, p) + 7) % p
    y = pow(y_sq, (p + 1) // 4, p)
    if pow(y, 2, p) != y_sq:
        return None
    return (x, y if y % 2 == 0 else p - y)


def cpoint(b):
    P = lift_x(b[1:33])
    if P is None or b[0] not in (2, 3) or len(b) != 33:
        raise ValueError("invalid compressed point")
    return P if b[0] == 2 else (P[0], p - P[1])


def cpoint_ext(b):
    return None if b == bytes(33) else cpoint(b)


def schnorr_sign(msg, seckey, aux_rand=bytes(32)):
    d0 = int_from_bytes(seckey)
    P = point_mul(G, d0)
    d = d0 if has_even_y(P) else n - d0
    t = bytes(a ^ b for a, b in zip(bytes_from_int(d), tagged_hash("BIP0340/aux", aux_rand)))
    k0 = int_from_bytes(tagged_hash("BIP0340/nonce", t + xbytes(P) + msg)) % n
    R = point_mul(G, k0)
    k = k0 if has_even_y(R) else n - k0
    e = int_from_bytes(tagged_hash("BIP0340/challenge", xbytes(R) + xbytes(P) + msg)) % n
    return xbytes(R) + bytes_from_int((k + e * d) % n)


def schnorr_verify(msg, pubkey, sig):
    P = lift_x(pubkey)
    r, s = int_from_bytes(sig[:32]), int_from_bytes(sig[32:])
    if P is None or r >= p or s >= n:
        return False
    e = int_from_bytes(tagged_hash("BIP0340/challenge", sig[:32] + pubkey + msg)) % n
    R = point_add(point_mul(G, s), point_mul(P, n - e))
    return R is not None and has_even_y(R) and R[0] == r


def individual_pk(seckey):
    return cbytes(point_mul(G, int_from_bytes(seckey)))


def key_sort(pubkeys):
    return sorted(pubkeys)


def key_agg_coeff(pubkeys, pk):
    second = next((k for k in pubkeys[1:] if k != pubkeys[0]), None)
    if pk == second:
        return 1
    L = tagged_hash("KeyAgg list", b"".join(pubkeys))
    return int_from_bytes(tagged_hash("KeyAgg coefficient", L + pk)) % n


def key_agg(pubkeys):
    """Returns the aggregate point Q (no tweaks: gacc = 1, tacc = 0)."""
    Q = None
    for pk in pubkeys:
        Q = point_add(Q, point_mul(cpoint(pk), key_agg_coeff(pubkeys, pk)))
    return Q


def nonce_from_label(label):
    k1 = int_from_bytes(hashlib.sha256(b"gossip-v2-test nonce 1 " + label).digest()) % n
    k2 = int_from_bytes(hashlib.sha256(b"gossip-v2-test nonce 2 " + label).digest()) % n
    return (k1, k2), cbytes(point_mul(G, k1)) + cbytes(point_mul(G, k2))


def nonce_agg(pubnonces):
    R1 = R2 = None
    for pn in pubnonces:
        R1 = point_add(R1, cpoint(pn[:33]))
        R2 = point_add(R2, cpoint(pn[33:]))
    return cbytes_ext(R1) + cbytes_ext(R2)


def session_values(aggnonce, pubkeys, msg):
    Q = key_agg(pubkeys)
    b = int_from_bytes(tagged_hash("MuSig/noncecoef", aggnonce + xbytes(Q) + msg)) % n
    R = point_add(cpoint_ext(aggnonce[:33]), point_mul(cpoint_ext(aggnonce[33:]), b))
    if R is None:
        R = G
    e = int_from_bytes(tagged_hash("BIP0340/challenge", xbytes(R) + xbytes(Q) + msg)) % n
    return Q, b, R, e


def partial_sign(secnonce, seckey, aggnonce, pubkeys, msg):
    Q, b, R, e = session_values(aggnonce, pubkeys, msg)
    k1, k2 = secnonce
    if not has_even_y(R):
        k1, k2 = n - k1, n - k2
    pk = individual_pk(seckey)
    g = 1 if has_even_y(Q) else n - 1
    d = (g * int_from_bytes(seckey)) % n
    a = key_agg_coeff(pubkeys, pk)
    return bytes_from_int((k1 + b * k2 + e * a * d) % n)


def partial_sig_verify(psig, pubnonce, pk, aggnonce, pubkeys, msg):
    Q, b, R, e = session_values(aggnonce, pubkeys, msg)
    s = int_from_bytes(psig)
    Re = point_add(cpoint(pubnonce[:33]), point_mul(cpoint(pubnonce[33:]), b))
    if not has_even_y(R):
        Re = (Re[0], p - Re[1])
    g = 1 if has_even_y(Q) else n - 1
    a = key_agg_coeff(pubkeys, pk)
    return point_mul(G, s) == point_add(Re, point_mul(cpoint(pk), (e * a * g) % n))


def partial_sig_agg(psigs, aggnonce, pubkeys, msg):
    Q, b, R, e = session_values(aggnonce, pubkeys, msg)
    s = sum(int_from_bytes(ps) for ps in psigs) % n
    return xbytes(R) + bytes_from_int(s)


TAG_PREFIX = b"lightning-blake2b"


def sha256(b):
    return hashlib.sha256(b).digest()


def privkey(label):
    """A deterministic private key for a label."""
    return sha256(b"gossip-v2-test key " + label.encode())


def pubkey(sk):
    return individual_pk(sk)


def bigsize(n):
    if n < 0xfd:
        return bytes([n])
    if n <= 0xffff:
        return b"\xfd" + n.to_bytes(2, "big")
    if n <= 0xffffffff:
        return b"\xfe" + n.to_bytes(4, "big")
    return b"\xff" + n.to_bytes(8, "big")


def tu(n):
    """Truncated unsigned integer: big-endian, no leading zero bytes."""
    b = n.to_bytes(8, "big").lstrip(b"\x00")
    return b


def tlv(t, v):
    return bigsize(t) + bigsize(len(v)) + v


def scid(block, tx, out):
    return ((block << 40) | (tx << 16) | out).to_bytes(8, "big")


def msg_hash(message_name, field_name, msg):
    tag = TAG_PREFIX + message_name.encode() + field_name.encode()
    th = sha256(tag)
    return sha256(th + th + msg)


def signed_range(records):
    """Canonical signed-range bytes: records with type 0..239, ascending."""
    return b"".join(tlv(t, v) for t, v in sorted(records) if t <= 239)


def wire(msg_type, records):
    return msg_type.to_bytes(2, "big") + b"".join(tlv(t, v) for t, v in sorted(records))


def taproot_output(internal_xonly, merkle_root):
    """BIP 341 output key; merkle_root None gives the BIP 86 tweak."""
    P = lift_x(internal_xonly)
    h = internal_xonly if merkle_root is None else internal_xonly + merkle_root
    t = int_from_bytes(tagged_hash("TapTweak", h))
    Q = point_add(P, point_mul(G, t))
    return xbytes(Q)


def compact_size(n):
    assert n < 0xfd
    return bytes([n])


def tapleaf(script):
    return tagged_hash("TapLeaf", bytes([0xc0]) + compact_size(len(script)) + script)


def musig_sign(signers, msg):
    """Run one MuSig2 session over every signer's key, as in Appendix A.

    signers: list of (label, sk). Returns the session description and the
    final BIP 340 signature."""
    sorted_pks = key_sort([pubkey(sk) for _, sk in signers])
    aggpk = xbytes(key_agg(sorted_pks))
    nonces = [nonce_from_label(label.encode()) for label, _ in signers]
    aggnonce = nonce_agg([pn for _, pn in nonces])
    psigs = []
    for (label, sk), (secnonce, pubnonce) in zip(signers, nonces):
        psig = partial_sign(secnonce, sk, aggnonce, sorted_pks, msg)
        assert partial_sig_verify(psig, pubnonce, pubkey(sk), aggnonce, sorted_pks, msg)
        psigs.append({"key": label, "pubkey": pubkey(sk).hex(),
                      "pubnonce": pubnonce.hex(), "partial_signature": psig.hex()})
    sig = partial_sig_agg([bytes.fromhex(x["partial_signature"]) for x in psigs],
                          aggnonce, sorted_pks, msg)
    assert schnorr_verify(msg, aggpk, sig)
    return {"u": len(sorted_pks), "sorted_pubkeys": [k.hex() for k in sorted_pks],
            "aggregate_key": aggpk.hex(), "aggnonce": aggnonce.hex(),
            "partial_signatures": psigs}, sig


def announcement(name, comment, owners, funders, short_channel_id, txid, out_index,
                 capacity, leaf_script=None, expiry_height=None):
    """owners: labels of the nodes in node_ids; funders: labels of the
    funding keys in bitcoin_keys."""
    node_sks = {l: privkey("node " + l) for l in owners}
    btc_sks = {l: privkey("bitcoin " + l) for l in funders}
    node_ids = sorted(pubkey(sk) for sk in node_sks.values())
    bitcoin_keys = key_sort([pubkey(sk) for sk in btc_sks.values()])
    internal = xbytes(key_agg(bitcoin_keys))
    merkle_root = tapleaf(leaf_script) if leaf_script is not None else None
    output_key = taproot_output(internal, merkle_root)
    records = [
        (4, short_channel_id),
        (6, tu(capacity)),
        (8, b"".join(node_ids)),
        (12, b"".join(bitcoin_keys)),
        (18, txid + out_index.to_bytes(2, "big")),
    ]
    if merkle_root is not None:
        records.append((16, merkle_root))
    if expiry_height is not None:
        records.append((20, expiry_height.to_bytes(4, "big")))
    msg = signed_range(records)
    h = msg_hash("channel_announcement_2", "signature", msg)
    signers = [("node " + l, sk) for l, sk in node_sks.items()] + \
              [("bitcoin " + l, sk) for l, sk in btc_sks.items()]
    session, sig = musig_sign(signers, h)
    records.append((240, sig))
    vec = {
        "name": name,
        "comment": comment,
        "private_keys": {lab: sk.hex() for lab, sk in signers},
        "node_ids": [k.hex() for k in node_ids],
        "bitcoin_keys": [k.hex() for k in bitcoin_keys],
        "internal_key": internal.hex(),
    }
    if leaf_script is not None:
        vec["leaf_script"] = leaf_script.hex()
        vec["merkle_root_hash"] = merkle_root.hex()
    vec.update({
        "output_key": output_key.hex(),
        "scriptpubkey": ("5120" + output_key.hex()),
        "signed_range": msg.hex(),
        "msg_hash": h.hex(),
        "musig2_session": session,
        "signature": sig.hex(),
        "message": wire(267, records).hex(),
    })
    return vec, node_sks, node_ids


def update(name, comment, node_sk, node_ids, short_channel_id, block_height,
           disable_flags=None, **fields):
    index = node_ids.index(pubkey(node_sk))
    scid_endpoint = short_channel_id + tu(index)
    records = [(2, scid_endpoint), (4, block_height.to_bytes(4, "big"))]
    if disable_flags is not None:
        records.append((6, bytes([disable_flags])))
    types = {"cltv_expiry_delta": (10, lambda v: v.to_bytes(2, "big")),
             "htlc_minimum_msat": (12, tu), "htlc_maximum_msat": (14, tu),
             "fee_base_msat": (16, tu), "fee_proportional_millionths": (18, tu)}
    for k, v in fields.items():
        t, enc = types[k]
        records.append((t, enc(v)))
    msg = signed_range(records)
    h = msg_hash("channel_update_2", "signature", msg)
    sig = schnorr_sign(h, node_sk)
    assert schnorr_verify(h, pubkey(node_sk)[1:], sig)
    records.append((240, sig))
    return {
        "name": name,
        "comment": comment,
        "node_id": pubkey(node_sk).hex(),
        "owner_index": index,
        "scid_endpoint": scid_endpoint.hex(),
        "signed_range": msg.hex(),
        "msg_hash": h.hex(),
        "signature": sig.hex(),
        "message": wire(271, records).hex(),
    }


def main():
    vectors = {"comment": "Gossip V2 test vectors for this specification: MsgHash tag prefix "
                          "\"lightning-blake2b\". Keys and nonces are derived from fixed "
                          "labels by tools/gossip-v2-vectors.py.",
               "channel_announcement_2": [], "channel_update_2": [], "onion_payload": []}

    # 1. A simple taproot channel: two owners, BIP 86 output, no merkle_root_hash.
    ca1, sks1, ids1 = announcement(
        "two-party simple taproot channel",
        "N = M = 2. The output key is the BIP 86 tweak of the aggregate funding key, "
        "so merkle_root_hash is absent.",
        ["alice", "bob"], ["alice", "bob"],
        scid(985000, 1, 0), sha256(b"gossip-v2-test txid 1"), 0, 1000000)
    vectors["channel_announcement_2"].append(ca1)

    # 2. A shared output with three owners and a timeout leaf for the first owner.
    server_x = individual_pk(privkey("bitcoin carol"))[1:]
    leaf = bytes([0x02, 0xc0, 0x0f, 0xb2, 0x75, 0x20]) + server_x + bytes([0xac])
    ca2, sks2, ids2 = announcement(
        "shared output, three owners, script tree",
        "N = M = 3. The script tree is one leaf, <4032> OP_CHECKSEQUENCEVERIFY "
        "OP_DROP <carol's bitcoin key> OP_CHECKSIG, so merkle_root_hash is that "
        "leaf's hash. expiry_height is set.",
        ["carol", "dave", "erin"], ["carol", "dave", "erin"],
        scid(985100, 7, 1), sha256(b"gossip-v2-test txid 2"), 1, 300000,
        leaf_script=leaf, expiry_height=1010000)
    vectors["channel_announcement_2"].append(ca2)

    # 3. Two owners, five funding keys.
    ca3, sks3, ids3 = announcement(
        "two owners, five funding keys",
        "N = 2, M = 5: three parties fund the output without routing through it.",
        ["frank", "grace"], ["frank", "grace", "heidi", "ivan", "judy"],
        scid(985200, 3, 0), sha256(b"gossip-v2-test txid 3"), 0, 500000)
    vectors["channel_announcement_2"].append(ca3)

    # channel_update_2 from owners of the shared output.
    third = [sk for sk in sks2.values() if pubkey(sk) == ids2[2]][0]
    vectors["channel_update_2"].append(update(
        "update from the owner at index 2",
        "scid_endpoint is the 8-byte short_channel_id followed by tu16 index 2.",
        third, ids2, scid(985100, 7, 1), 985150,
        cltv_expiry_delta=144, htlc_maximum_msat=200000000, fee_base_msat=500,
        fee_proportional_millionths=100))
    first = [sk for sk in sks2.values() if pubkey(sk) == ids2[0]][0]
    vectors["channel_update_2"].append(update(
        "whole-output disable from the owner at index 0",
        "Index 0 adds no bytes to scid_endpoint. disable_flags sets incoming, "
        "outgoing and whole_output (bits 1, 2 and 3).",
        first, ids2, scid(985100, 7, 1), 985160, disable_flags=0x0e))

    # Onion payload for a hop into the shared output.
    payload = (tlv(2, tu(150000000)) + tlv(4, tu(985300)) +
               tlv(6, scid(985100, 7, 1)) + tlv(513, tu(2)))
    vectors["onion_payload"].append({
        "name": "hop into a shared output",
        "comment": "amt_to_forward 150000000, outgoing_cltv_value 985300, "
                   "short_channel_id of the three-owner output, next_owner_index 2.",
        "payload": (bigsize(len(payload)) + payload).hex(),
    })
    json.dump(vectors, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
