import ccxt
import time
import math
import logging
from datetime import datetime

# ══════════════════════════════════════════
# LOGGING
# ══════════════════════════════════════════
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | %(message)s'
)
log = logging.getLogger(__name__)

# ══════════════════════════════════════════
# AYARLAR — BURAYA KENDİ BİLGİLERİNİ GİR
# ══════════════════════════════════════════
API_KEY      = "BURAYA_API_KEY"
API_SECRET   = "BURAYA_SECRET_KEY"
PASSPHRASE   = "BURAYA_PASSPHRASE"

SYMBOL       = "BTC/USDT:USDT"   # Değişken — istediğin coini yaz
TIMEFRAME    = "5m"               # 5 dakika
KASA         = 210.0              # USDT
RISK_YUZDE   = 0.01               # %1 risk = 2.1 USDT
MIN_IC_MUM   = 1                  # Minimum iç mum sayısı
MAX_LEVERAGE = 20                 # Maximum kaldıraç limiti

# ══════════════════════════════════════════
# BORSA BAĞLANTISI
# ══════════════════════════════════════════
exchange = ccxt.bitget({
    'apiKey'  : API_KEY,
    'secret'  : API_SECRET,
    'password': PASSPHRASE,
    'options' : {'defaultType': 'swap'},  # Futures
})

# ══════════════════════════════════════════
# MEVCUT POZİSYON KONTROLÜ
# ══════════════════════════════════════════
def pozisyon_var_mi(symbol):
    try:
        pozisyonlar = exchange.fetch_positions([symbol])
        for p in pozisyonlar:
            if float(p['contracts']) > 0:
                log.info(f"Mevcut pozisyon var: {p['side']} {p['contracts']} kontrat")
                return True
        return False
    except Exception as e:
        log.error(f"Pozisyon kontrol hatasi: {e}")
        return True  # Hata durumunda güvenli taraf

# ══════════════════════════════════════════
# MUM VERİSİ ÇEK
# ══════════════════════════════════════════
def mum_cek(symbol, timeframe, limit=50):
    try:
        ohlcv = exchange.fetch_ohlcv(symbol, timeframe, limit=limit)
        # Her satır: [timestamp, open, high, low, close, volume]
        return ohlcv
    except Exception as e:
        log.error(f"Mum verisi alinamadi: {e}")
        return []

# ══════════════════════════════════════════
# INSIDE BAR TESPITI
# Kural 1: Ana bar belirlenir
# Kural 2: Ana bar içinde en az MIN_IC_MUM mum olmalı
# Kural 3: Tüm iç mumlar ana barın içinde kalmalı
# Kural 4: Son kapanan mum (en yeni) dışarı kapanış yapmalı
# ══════════════════════════════════════════
def inside_bar_bul(mumlar):
    # mumlar[-1] = en son kapanan mum (breakout adayı)
    # mumlar[-2] = bir önceki mum
    # mumlar[-N] = ana bar adayı

    # En az 3 mum lazım (1 ana bar + 1 iç mum + 1 breakout)
    if len(mumlar) < 3:
        return None

    son_mum = mumlar[-1]
    son_close = son_mum[4]
    son_high  = son_mum[2]
    son_low   = son_mum[3]

    # Geriye doğru ana bar ara (max 12 bar)
    for lb in range(MIN_IC_MUM + 1, 12):
        if lb >= len(mumlar) - 1:
            break

        ana_bar  = mumlar[-(lb + 1)]
        ana_high = ana_bar[2]
        ana_low  = ana_bar[3]

        # Aradaki mumlar içeride mi?
        tam_icerde  = True
        ic_mum_sayac = 0

        for j in range(1, lb):
            kontrol_mum = mumlar[-(j + 1)]
            k_high = kontrol_mum[2]
            k_low  = kontrol_mum[3]

            if k_high <= ana_high and k_low >= ana_low:
                ic_mum_sayac += 1
            else:
                tam_icerde = False
                break

        # Yeterli iç mum var ve hepsi içeride
        if tam_icerde and ic_mum_sayac >= MIN_IC_MUM:

            # Son mum kapanışla dışarı çıkıyor mu?
            if son_close > ana_high:
                log.info(f"INSIDE BAR BUY tespit edildi! Ana bar: H={ana_high} L={ana_low} | Ic mum: {ic_mum_sayac}")
                return {
                    'yon'       : 'BUY',
                    'ana_high'  : ana_high,
                    'ana_low'   : ana_low,
                    'ic_mum'    : ic_mum_sayac,
                    'son_close' : son_close,
                    'son_high'  : son_high,
                    'son_low'   : son_low,
                }

            elif son_close < ana_low:
                log.info(f"INSIDE BAR SELL tespit edildi! Ana bar: H={ana_high} L={ana_low} | Ic mum: {ic_mum_sayac}")
                return {
                    'yon'       : 'SELL',
                    'ana_high'  : ana_high,
                    'ana_low'   : ana_low,
                    'ic_mum'    : ic_mum_sayac,
                    'son_close' : son_close,
                    'son_high'  : son_high,
                    'son_low'   : son_low,
                }

    return None

# ══════════════════════════════════════════
# FİBO SEVİYELERİ
# Giriş : Fibo 0.618
# Çıkış : Fibo 3.0
# Stop  : Ana barın karşı tarafı
# ══════════════════════════════════════════
def fibo_hesapla(sinyal):
    aralik   = sinyal['ana_high'] - sinyal['ana_low']
    yon      = sinyal['yon']

    if yon == 'BUY':
        giris = sinyal['ana_high'] - aralik * 0.382   # 0.618 seviyesi (yukari yonde)
        tp    = sinyal['ana_high'] + aralik * 2.0      # Fibo 3.0 seviyesi
        sl    = sinyal['ana_low']                      # Ana barın dibi
    else:  # SELL
        giris = sinyal['ana_low']  + aralik * 0.382   # 0.618 seviyesi (asagi yonde)
        tp    = sinyal['ana_low']  - aralik * 2.0      # Fibo 3.0 seviyesi
        sl    = sinyal['ana_high']                     # Ana barın tepesi

    return {
        'giris': round(giris, 4),
        'tp'   : round(tp,    4),
        'sl'   : round(sl,    4),
    }

# ══════════════════════════════════════════
# KALDIRAC VE POZİSYON BOYUTU HESAPLA
# Max zarar = Kasa * %1 = 2.1 USDT
# ══════════════════════════════════════════
def risk_hesapla(giris, sl):
    max_zarar   = KASA * RISK_YUZDE          # 2.1 USDT
    sl_mesafe   = abs(giris - sl)            # SL mesafesi (fiyat farkı)
    sl_yuzde    = sl_mesafe / giris          # SL yüzdesi

    if sl_yuzde == 0:
        return None

    # Kaldıraç: max_zarar = pozisyon_buyuklugu * sl_yuzde
    # pozisyon = kasa * kaldirac
    # kaldirac = max_zarar / (kasa * sl_yuzde)
    kaldirac = math.ceil(max_zarar / (KASA * sl_yuzde))
    kaldirac = max(1, min(kaldirac, MAX_LEVERAGE))  # 1-20 arası sınırla

    pozisyon_usdt = KASA * kaldirac
    miktar_coin   = pozisyon_usdt / giris

    log.info(f"Risk Hesabi: MaxZarar={max_zarar}$ | SL%={round(sl_yuzde*100,2)}% | Kaldirac={kaldirac}x | Pozisyon={round(pozisyon_usdt,2)}$")

    return {
        'kaldirac'     : kaldirac,
        'pozisyon_usdt': round(pozisyon_usdt, 2),
        'miktar_coin'  : round(miktar_coin,   6),
    }

# ══════════════════════════════════════════
# KALDIRAC AYARLA
# ══════════════════════════════════════════
def kaldirac_ayarla(symbol, kaldirac):
    try:
        exchange.set_leverage(kaldirac, symbol)
        log.info(f"Kaldirac ayarlandi: {kaldirac}x")
    except Exception as e:
        log.error(f"Kaldirac ayarlanamadi: {e}")

# ══════════════════════════════════════════
# EMİR GÖNDER
# ══════════════════════════════════════════
def emir_gonder(symbol, yon, miktar, giris, tp, sl, kaldirac):
    try:
        kaldirac_ayarla(symbol, kaldirac)

        taraf = 'buy' if yon == 'BUY' else 'sell'

        # Limit giriş emri (Fibo 0.618 seviyesinden)
        emir = exchange.create_order(
            symbol = symbol,
            type   = 'limit',
            side   = taraf,
            amount = miktar,
            price  = giris,
            params = {
                'stopLoss'  : {'triggerPrice': sl, 'type': 'market'},
                'takeProfit': {'triggerPrice': tp, 'type': 'market'},
            }
        )

        log.info(f"EMİR GÖNDERİLDİ ✅")
        log.info(f"  Yon     : {yon}")
        log.info(f"  Giris   : {giris}")
        log.info(f"  TP      : {tp}")
        log.info(f"  SL      : {sl}")
        log.info(f"  Miktar  : {miktar} coin")
        log.info(f"  Kaldirac: {kaldirac}x")

        return emir

    except Exception as e:
        log.error(f"Emir gonderilemedi: {e}")
        return None

# ══════════════════════════════════════════
# ANA DÖNGÜ
# ══════════════════════════════════════════
def main():
    log.info("=" * 50)
    log.info("INSIDE BAR BOT BASLADI")
    log.info(f"Sembol   : {SYMBOL}")
    log.info(f"Timeframe: {TIMEFRAME}")
    log.info(f"Kasa     : {KASA} USDT")
    log.info(f"Risk     : %{RISK_YUZDE * 100} = {KASA * RISK_YUZDE} USDT")
    log.info("=" * 50)

    while True:
        try:
            # Pozisyon varsa bekle
            if pozisyon_var_mi(SYMBOL):
                log.info("Pozisyon mevcut, yeni sinyal aranmiyor...")
                time.sleep(60)
                continue

            # Mum verisi çek
            mumlar = mum_cek(SYMBOL, TIMEFRAME, limit=50)
            if not mumlar:
                time.sleep(30)
                continue

            # Inside Bar tespit et
            sinyal = inside_bar_bul(mumlar)

            if sinyal:
                # Fibo seviyeleri hesapla
                fibo = fibo_hesapla(sinyal)
                log.info(f"Fibo Giris: {fibo['giris']} | TP: {fibo['tp']} | SL: {fibo['sl']}")

                # Risk ve kaldıraç hesapla
                risk = risk_hesapla(fibo['giris'], fibo['sl'])
                if not risk:
                    log.warning("Risk hesaplanamadi, sinyal atlandi")
                    time.sleep(30)
                    continue

                # Emri gönder
                emir_gonder(
                    symbol   = SYMBOL,
                    yon      = sinyal['yon'],
                    miktar   = risk['miktar_coin'],
                    giris    = fibo['giris'],
                    tp       = fibo['tp'],
                    sl       = fibo['sl'],
                    kaldirac = risk['kaldirac'],
                )

            else:
                log.info(f"[{datetime.now().strftime('%H:%M:%S')}] Inside Bar yok, bekleniyor...")

            # 5 dakika bekle (bir sonraki mum kapanışı)
            time.sleep(300)

        except KeyboardInterrupt:
            log.info("Bot durduruldu.")
            break
        except Exception as e:
            log.error(f"Beklenmeyen hata: {e}")
            time.sleep(30)

if __name__ == "__main__":
    main()
