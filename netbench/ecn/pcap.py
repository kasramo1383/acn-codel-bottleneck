"""Read classic Ethernet pcap headers without a tshark/scapy dependency."""

import socket
import struct

SERVER = "10.77.1.1"
CLIENT = "10.77.3.2"


def inspect_capture(path, port=8080):
    flows = {}
    endpoints = set()
    result = dict(packets=0, ect=0, ce=0, ece=0, cwr=0)
    with open(path, "rb") as handle:
        header = handle.read(24)
        formats = {b"\xd4\xc3\xb2\xa1": "<", b"\xa1\xb2\xc3\xd4": ">",
                   b"\x4d\x3c\xb2\xa1": "<", b"\xa1\xb2\x3c\x4d": ">"}
        if len(header) != 24 or header[:4] not in formats:
            raise ValueError("capture must be classic pcap")
        endian = formats[header[:4]]
        major, minor, _, _, snaplen, linktype = struct.unpack(endian + "HHIIII", header[4:])
        if (major, minor) != (2, 4) or linktype != 1 or snaplen < 74:
            raise ValueError("capture requires Ethernet and complete TCP/IP headers")
        while True:
            record = handle.read(16)
            if not record:
                break
            if len(record) != 16:
                raise ValueError("truncated pcap record")
            _, _, captured, original = struct.unpack(endian + "IIII", record)
            if not 14 <= captured <= min(snaplen, 1048576) or original < captured:
                raise ValueError("invalid captured length")
            packet = handle.read(captured)
            if len(packet) != captured:
                raise ValueError("truncated pcap packet")
            offset = 14
            protocol = struct.unpack("!H", packet[12:14])[0]
            while protocol in (0x8100, 0x88a8):
                if len(packet) < offset + 4:
                    raise ValueError("truncated VLAN header")
                protocol = struct.unpack("!H", packet[offset + 2:offset + 4])[0]
                offset += 4
            if protocol != 0x0800:
                continue
            if len(packet) < offset + 20:
                raise ValueError("truncated IP header")
            ip = packet[offset:]
            ihl = (ip[0] & 15) * 4
            if ip[0] >> 4 != 4 or ihl < 20 or len(ip) < ihl + 20:
                raise ValueError("invalid/truncated IP/TCP header")
            if ip[9] != 6:
                continue
            source, destination = socket.inet_ntoa(ip[12:16]), socket.inet_ntoa(ip[16:20])
            if {source, destination} != {SERVER, CLIENT}:
                continue
            if struct.unpack("!H", ip[6:8])[0] & 0x3fff:
                raise ValueError("fragmented TCP packet in ECN capture")
            tcp = ip[ihl:]
            source_port, destination_port = struct.unpack("!HH", tcp[:4])
            serverward = destination == SERVER
            if (destination_port if serverward else source_port) != port:
                continue
            tcp_length = (tcp[12] >> 4) * 4
            total = struct.unpack("!H", ip[2:4])[0]
            if tcp_length < 20 or len(tcp) < tcp_length or total < ihl + tcp_length:
                raise ValueError("invalid/truncated TCP header")
            key = (source_port if serverward else destination_port, port)
            endpoints.add(key)
            flags = tcp[13]
            result["packets"] += 1
            if flags & 2:
                field = "syn" if serverward and not flags & 16 else "synack" if not serverward and flags & 16 else None
                if field:
                    sequence, acknowledgment = struct.unpack("!II", tcp[4:12])
                    initial_sequence = sequence if field == "syn" else (acknowledgment - 1) & 0xffffffff
                    flow = flows.setdefault(key + (initial_sequence,),
                                            dict(syn=None, synack=None, offered=False, downgraded=False))
                    ecn_flags = flags & 0xc0
                    sequence_key = field + "_sequence"
                    if flow[field] is not None and flow[sequence_key] != sequence:
                        raise ValueError("inconsistent retransmitted handshake sequence")
                    expected = 0xc0 if field == "syn" else 0x40
                    if ecn_flags not in (0, expected):
                        raise ValueError("unsupported ECN handshake flags")
                    if flow[field] is not None and flow[field] != ecn_flags:
                        if flow[field] == expected and ecn_flags == 0:
                            flow["downgraded"] = True
                        else:
                            raise ValueError("inconsistent retransmitted ECN handshake")
                    flow["offered"] |= field == "syn" and ecn_flags == 0xc0
                    flow[field] = ecn_flags
                    flow[sequence_key] = sequence
                continue
            if not serverward and total > ihl + tcp_length:
                result["ect"] += (ip[1] & 3) in (1, 2)
                result["ce"] += (ip[1] & 3) == 3
            if serverward and flags & 0x40:
                result["ece"] += 1
            if not serverward and flags & 0x80:
                result["cwr"] += 1
    if not result["packets"]:
        raise ValueError("capture has no workload TCP flows")
    missing_handshakes = endpoints - {key[:2] for key in flows}
    result.update(flows=len(flows) + len(missing_handshakes), complete_handshakes=0,
                  negotiated=0, disabled=0, fallback=0)
    for flow in flows.values():
        if flow["syn"] is not None and flow["synack"] is not None:
            result["complete_handshakes"] += 1
            result["negotiated"] += flow["offered"] and flow["synack"] == 0x40
            fallback = flow["offered"] and flow["downgraded"] and flow["synack"] == 0
            result["fallback"] += fallback
            result["disabled"] += (flow["syn"] == 0 and flow["synack"] == 0
                                   and not flow["offered"] and not flow["downgraded"])
    return result
