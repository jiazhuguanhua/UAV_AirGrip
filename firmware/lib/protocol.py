"""Line protocol with CRC16 for USB CDC communication."""


def crc16_modbus(data_bytes):
    """Compute CRC16/MODBUS (poly 0xA001, init 0xFFFF)."""
    crc = 0xFFFF
    for b in data_bytes:
        crc ^= b
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def _crc_text(body):
    return "%04X" % crc16_modbus(body.encode("utf-8"))


def encode_frame(seq, cmd, payload=""):
    """Create frame: @<seq>|<cmd>|<payload>|<crc>\n"""
    body = "%s|%s|%s" % (seq, cmd, payload)
    return "@%s|%s\n" % (body, _crc_text(body))


def parse_frame(line):
    """Parse and verify one frame.

    Returns tuple: (ok, result)
    - ok=True, result=dict(seq, cmd, payload)
    - ok=False, result=str(error_code)
    """
    if line is None:
        return False, "EMPTY"

    text = line.strip()
    if not text:
        return False, "EMPTY"
    if not text.startswith("@"):
        return False, "BAD_PREFIX"

    parts = text[1:].split("|")
    if len(parts) != 4:
        return False, "BAD_FIELDS"

    seq, cmd, payload, crc_text = parts
    body = "%s|%s|%s" % (seq, cmd, payload)
    expect_crc = _crc_text(body)
    if crc_text.upper() != expect_crc:
        return False, "BAD_CRC"

    cmd = cmd.strip().upper()
    return True, {"seq": seq.strip(), "cmd": cmd, "payload": payload.strip()}


def parse_kv_payload(payload):
    """Parse key-value list: key1=val1;key2=val2"""
    result = {}
    if not payload:
        return result

    items = payload.split(";")
    for item in items:
        item = item.strip()
        if not item:
            continue
        if "=" not in item:
            result[item] = ""
            continue
        k, v = item.split("=", 1)
        result[k.strip().lower()] = v.strip()
    return result
