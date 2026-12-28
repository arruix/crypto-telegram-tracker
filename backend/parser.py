import html
import re

def normalize_coin(coin: str) -> str:
    cleaned = coin.upper().replace("#", "").strip()
    if cleaned.endswith("USDT") and "/" not in cleaned:
        cleaned = cleaned.replace("USDT", "/USDT")
    cleaned = cleaned.replace("-", "/").replace("_", "/")
    return cleaned

def is_stop_loss_update(text: str) -> bool:
    """Detecta cierres/avisos de Stop Loss sin falsos positivos con monedas como SLX."""
    if not text:
        return False
    if "❌" in text:
        return True
    if re.search(r"\bStop\s*Loss\b", text, re.IGNORECASE):
        return True
    if re.search(r"\bSL\s*(?:Hit|Reached|Done|Triggered|Closed)\b", text, re.IGNORECASE):
        return True
    if re.search(r"\bSL\s*[:\-]\s*[\d.]", text, re.IGNORECASE):
        return True
    return False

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

    # 3. Leverage (supports decimals like 12.5X; ignores coin names like 1000XEC)
    leverage = "20X"
    leverage_match = (
        re.search(r"Margin\s+mode:.*?\((\d+(?:\.\d+)?)\s*X\)", text, re.IGNORECASE)
        or re.search(r"\((\d+(?:\.\d+)?)\s*X\)", text, re.IGNORECASE)
        or re.search(r"(?:Leverage|Lev)[:\s]+(\d+(?:\.\d+)?)\s*X(?![A-Za-z0-9])", text, re.IGNORECASE)
        or re.search(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*X(?![A-Za-z0-9])", text, re.IGNORECASE)
    )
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
    is_stop_loss_hit = is_stop_loss_update(text)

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

SQUARE_NOISE = {
    "THE", "AND", "FOR", "YOU", "ARE", "NOT", "THIS", "THAT", "WITH", "FROM", "HAVE", "WILL",
    "LONG", "SHORT", "SPOT", "FUTURES", "FUTURE", "PERP", "PERPS", "LEVERAGE", "MARGIN",
    "PUMP", "DUMP", "MOON", "BULL", "BEAR", "BULLISH", "BEARISH", "SIGNAL", "TRADE",
    "ENTRY", "TARGET", "STOP", "LOSS", "PROFIT", "RISK", "HOLD", "HODL", "BUY", "SELL",
    "USDT", "BUSD", "USDC", "FDUSD", "TUSD", "USD", "EUR", "GBP",
    "BINANCE", "SQUARE", "TELEGRAM", "TWITTER", "YOUTUBE", "ALPHA", "GEMS", "GEM",
    "AIRDROP", "LISTING", "NEW", "NOW", "TODAY", "WEEK", "ATH", "ATL", "RSI", "EMA", "VWAP",
    "HTTP", "HTTPS", "WWW", "COM", "HTML", "AMP", "CEO", "KOL", "VIP", "PRO", "APP", "WEB",
    "API", "NEWS", "LIVE", "VIDEO", "POST", "FOLLOW", "LIKE", "SHARE", "COMMENT",
}

SQUARE_ALIASES = {
    "BITCOIN": "BTC",
    "ETHEREUM": "ETH",
    "SOLANA": "SOL",
    "DOGECOIN": "DOGE",
    "RIPPLE": "XRP",
    "CARDANO": "ADA",
    "AVALANCHE": "AVAX",
    "POLKADOT": "DOT",
    "CHAINLINK": "LINK",
    "LITECOIN": "LTC",
    "POLYGON": "POL",
    "MATIC": "POL",
}

LONG_HINT = re.compile(
    r"\b(longs?|buys?|alcista|compra(?:r|s)?|bullish|moon|breakout|squeeze|acumul\w*|pump(?:ing)?|calls?)\b",
    re.IGNORECASE,
)
SHORT_HINT = re.compile(
    r"\b(shorts?|sell|bajista|venta(?:s)?|vender|bearish|dump(?:ing)?|rejection|puts?)\b",
    re.IGNORECASE,
)

def _normalize_square_coin(raw: str) -> str:
    coin = re.sub(r"[^A-Za-z0-9]", "", raw or "").upper()
    if coin.endswith("USDT"):
        coin = coin[:-4]
    elif coin.endswith("BUSD"):
        coin = coin[:-4]
    return SQUARE_ALIASES.get(coin, coin)

def extract_square_mentions(text: str, valid_coins: set) -> list:
    """Pull tickers and LONG/SHORT bias out of a pasted Binance Square feed."""
    raw = html.unescape(text or "")
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = re.sub(r"https?://\S+", " ", raw)
    if not raw.strip():
        return []

    valid = {str(c).upper() for c in (valid_coins or set())}
    mentions = {}

    def add(token: str, start: int, end: int, weight: int = 1):
        coin = _normalize_square_coin(token)
        if not coin or len(coin) < 2 or coin in SQUARE_NOISE:
            return
        if valid and coin not in valid:
            thousand = f"1000{coin}"
            if thousand in valid:
                coin = thousand
            else:
                return
        line_start = raw.rfind("\n", 0, start) + 1
        line_end = raw.find("\n", end)
        if line_end < 0:
            line_end = len(raw)
        ctx = raw[line_start:line_end]
        long_votes = len(LONG_HINT.findall(ctx))
        short_votes = len(SHORT_HINT.findall(ctx))
        snippet = re.sub(r"\s+", " ", ctx).strip()
        if len(snippet) > 180:
            snippet = snippet[:177] + "…"
        row = mentions.setdefault(coin, {
            "coin": coin,
            "mentions": 0,
            "long_votes": 0,
            "short_votes": 0,
            "snippets": [],
        })
        row["mentions"] += weight
        row["long_votes"] += long_votes
        row["short_votes"] += short_votes
        if snippet and snippet not in row["snippets"] and len(row["snippets"]) < 3:
            row["snippets"].append(snippet)

    for match in re.finditer(r"\$([A-Za-z][A-Za-z0-9]{1,14})", raw):
        add(match.group(1), match.start(), match.end(), 3)
    for match in re.finditer(r"#([A-Za-z][A-Za-z0-9]{1,14})", raw):
        add(match.group(1), match.start(), match.end(), 2)
    for match in re.finditer(r"\b([A-Za-z][A-Za-z0-9]{1,14})[/_-]USDT\b", raw, re.IGNORECASE):
        add(match.group(1), match.start(), match.end(), 2)
    for match in re.finditer(r"\b([A-Za-z][A-Za-z0-9]{1,14})USDT\b", raw, re.IGNORECASE):
        add(match.group(1), match.start(), match.end(), 2)
    for alias, coin in SQUARE_ALIASES.items():
        for match in re.finditer(rf"\b{alias}\b", raw, re.IGNORECASE):
            add(coin, match.start(), match.end(), 2)

    tagged = sum(row["mentions"] for row in mentions.values())
    for match in re.finditer(r"\b([A-Za-z]{2,12})\b", raw):
        token = match.group(1).upper()
        if valid and token in valid:
            add(token, match.start(), match.end(), 1)
        elif tagged == 0:
            add(token, match.start(), match.end(), 1)

    rows = []
    for row in mentions.values():
        if row["long_votes"] > row["short_votes"]:
            direction = "LONG"
        elif row["short_votes"] > row["long_votes"]:
            direction = "SHORT"
        else:
            direction = "LONG"
        rows.append({
            "coin": row["coin"],
            "mentions": row["mentions"],
            "direction": direction,
            "snippets": row["snippets"],
        })
    rows.sort(key=lambda r: r["mentions"], reverse=True)
    return rows
