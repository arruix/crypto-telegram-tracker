import re

def normalize_coin(coin: str) -> str:
    cleaned = coin.upper().replace("#", "").strip()
    if cleaned.endswith("USDT") and "/" not in cleaned:
        cleaned = cleaned.replace("USDT", "/USDT")
    cleaned = cleaned.replace("-", "/").replace("_", "/")
    return cleaned

def parse_signal_text(text: str) -> dict:
    """
    Returns a dictionary of parsed fields if it matches a signal format, else None.
    """
    lines = [line.strip() for line in text.split("\n")]
    
    # 1. Direction (LONG / SHORT)
    direction = None
    for line in lines:
        if re.search(r"Long", line, re.IGNORECASE) or "🟢" in line:
            if re.search(r"Long", line, re.IGNORECASE):
                direction = "LONG"
                break
        if re.search(r"Short", line, re.IGNORECASE) or "🔴" in line:
            if re.search(r"Short", line, re.IGNORECASE):
                direction = "SHORT"
                break
                
    if not direction:
        # Fallback check on whole text
        if re.search(r"\bLong\b", text, re.IGNORECASE) and not re.search(r"\bShort\b", text, re.IGNORECASE):
            direction = "LONG"
        elif re.search(r"\bShort\b", text, re.IGNORECASE) and not re.search(r"\bLong\b", text, re.IGNORECASE):
            direction = "SHORT"
        else:
            return None

    # 2. Coin
    coin = None
    coin_match = re.search(r"Name:\s*([A-Za-z0-9/_-]+)", text, re.IGNORECASE)
    if coin_match:
        coin = normalize_coin(coin_match.group(1))
    else:
        hash_match = re.search(r"#([A-Za-z0-9/_-]+)", text)
        if hash_match:
            coin = normalize_coin(hash_match.group(1))
        else:
            usdt_match = re.search(r"([A-Z0-9]+)/USDT", text, re.IGNORECASE)
            if usdt_match:
                coin = normalize_coin(usdt_match.group(0))
            else:
                return None  # No coin name found

    # 3. Leverage
    leverage = "20X"
    leverage_match = re.search(r"Margin mode:.*\((\d+)X\)", text, re.IGNORECASE) or \
                     re.search(r"\((\d+)X\)", text, re.IGNORECASE) or \
                     re.search(r"(\d+)\s*X", text, re.IGNORECASE)
    if leverage_match:
        leverage = leverage_match.group(1) + "X"

    # 4. Entry Price
    entry_price = 0.0
    # Match "Entry price(USDT):" followed by numeric line
    entry_header_idx = -1
    for idx, line in enumerate(lines):
        if re.search(r"Entry\s+price", line, re.IGNORECASE):
            entry_header_idx = idx
            break
    if entry_header_idx != -1 and entry_header_idx + 1 < len(lines):
        next_line = lines[entry_header_idx + 1]
        try:
            # strip non-numeric except dot
            clean_price = re.sub(r"[^\d.]", "", next_line)
            entry_price = float(clean_price)
        except ValueError:
            pass

    if entry_price == 0.0:
        entry_match = re.search(r"Entry\s*(?:Price)?:\s*([\d.]+)", text, re.IGNORECASE)
        if entry_match:
            entry_price = float(entry_match.group(1))

    # 5. Targets
    targets = []
    for line in lines:
        # Match line formats like "1) 13.826"
        target_match = re.match(r"^(\d+)\)\s*([\d.]+)", line)
        if target_match:
            try:
                targets.append(float(target_match.group(2)))
            except ValueError:
                pass

    if not targets:
        target_list_match = re.search(r"Targets.*?:\s*([\d.,\s-]+)", text, re.IGNORECASE)
        if target_list_match:
            parts = re.split(r"[\s,;-]+", target_list_match.group(1))
            for p in parts:
                try:
                    targets.append(float(p.strip()))
                except ValueError:
                    pass

    # 6. Stop Loss
    stop_loss = None
    sl_match = re.search(r"Stop\s*Loss\s*(?:\(USDT\))?:\s*([\d.]+)", text, re.IGNORECASE) or \
               re.search(r"SL:\s*([\d.]+)", text, re.IGNORECASE)
    if sl_match:
        stop_loss = float(sl_match.group(1))

    return {
        "coin": coin,
        "direction": direction,
        "leverage": leverage,
        "entry_price": entry_price,
        "targets": targets,
        "stop_loss": stop_loss
    }

def parse_update_text(text: str) -> dict:
    """
    Returns update fields if matched, else None.
    """
    is_target_hit = "Target #" in text and ("Done" in text or "Hit" in text)
    is_profit_msg = "Current profit:" in text or "ROI" in text or "%" in text
    is_stop_loss_hit = re.search(r"Stop\s*Loss", text, re.IGNORECASE) or \
                       re.search(r"SL\s*(?:Hit|Reached|Done)", text, re.IGNORECASE) or \
                       "❌" in text

    if not is_target_hit and not is_profit_msg and not is_stop_loss_hit:
        return None

    coin = None
    coin_emoji_match = re.search(r"(?:💸|💵|🪙)\s*([A-Za-z0-9/_-]+)", text, re.IGNORECASE)
    if coin_emoji_match:
        coin = normalize_coin(coin_emoji_match.group(1))
    else:
        usdt_match = re.search(r"([A-Z0-9]+)/USDT", text, re.IGNORECASE)
        if usdt_match:
            coin = normalize_coin(usdt_match.group(0))
        else:
            # check lines
            for line in text.split("\n"):
                if re.match(r"^[A-Z0-9]{2,10}/USDT$", line.strip().upper()):
                    coin = normalize_coin(line.strip())
                    break

    target_hit = None
    target_match = re.search(r"Target\s*#?(\d+)\s*(?:Done|Hit)", text, re.IGNORECASE)
    if target_match:
        target_hit = int(target_match.group(1))

    profit_percent = None
    profit_match = re.search(r"Current\s+profit:\s*([\d.]+)%", text, re.IGNORECASE) or \
                   re.search(r"ROI:\s*\+?([\d.]+)%", text, re.IGNORECASE) or \
                   re.search(r"\+([\d.]+)%", text)
    if profit_match:
        try:
            profit_percent = float(profit_match.group(1))
        except ValueError:
            pass

    if is_stop_loss_hit and profit_percent is None:
        profit_percent = -100.0

    if not coin:
        # Fallback to quoted channel message prefix if present
        quoted_match = re.search(r"Name:\s*([A-Za-z0-9/_-]+)", text, re.IGNORECASE)
        if quoted_match:
            coin = normalize_coin(quoted_match.group(1))
        else:
            return None

    return {
        "coin": coin,
        "target_hit": target_hit,
        "profit_percent": profit_percent,
        "raw_text": text
    }
