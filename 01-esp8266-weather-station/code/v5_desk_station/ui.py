def oled_pwr(oled, on):
    if on:
        if hasattr(oled, "poweron"):
            oled.poweron()
    else:
        oled.fill(0)
        oled.show()
        if hasattr(oled, "poweroff"):
            oled.poweroff()

def draw_pet(oled, dry, blink_eye):
    oled.rect(8, 20, 40, 38, 1)
    if blink_eye:
        oled.hline(16, 33, 6, 1)
        oled.hline(34, 33, 6, 1)
    else:
        oled.fill_rect(17, 30, 5, 6, 1)
        oled.fill_rect(35, 30, 5, 6, 1)
    if dry:
        oled.hline(23, 46, 10, 1)
        oled.pixel(22, 47, 1)
        oled.pixel(33, 47, 1)
        if not blink_eye:
            oled.fill_rect(43, 25, 2, 5, 1)
    else:
        oled.hline(23, 46, 10, 1)
        oled.pixel(22, 45, 1)
        oled.pixel(33, 45, 1)

def render(oled, st, cfg, ip):
    oled.fill(0)
    pg = cfg["page"]
    oled.text("{} P{}/4".format(st["tstr"], pg + 1), 8, 4, 1)
    oled.hline(0, 16, 128, 1)
    in_t, in_h = st["in_t"], st["in_h"]
    out_t, out_h = st["out_t"], st["out_h"]
    if pg == 0:
        dry = (in_h is not None and in_h < cfg["humi_low"])
        draw_pet(oled, dry, (st["sec"] % 4 == 0))
        oled.text("T:{}C".format(in_t if in_t is not None else "--"), 56, 23, 1)
        oled.text("H:{}%".format(in_h if in_h is not None else "--"), 56, 36, 1)
        oled.text("DRY! H2O" if dry else "HAPPY :)", 56, 50, 1)
    elif pg == 1:
        oled.text("IN : {:>2}C {:>2}%".format(in_t, in_h) if in_t is not None else "IN : --C --%", 6, 22, 1)
        oled.text("OUT:{:>3}C {:>2}%".format(int(round(out_t)), int(round(out_h))) if out_t is not None else "OUT: --C --%", 6, 36, 1)
        oled.hline(0, 48, 128, 1)
        oled.text("DRY! Humidify" if (in_h is not None and in_h < cfg["humi_low"]) else ip, 4, 53, 1)
    elif pg == 2:
        ps = st["pomo_s"]
        oled.text("POMODORO", 32, 20, 1)
        oled.text("{:02d}:{:02d}".format(ps // 60, ps % 60), 44, 34, 1)
        oled.rect(14, 49, 100, 8, 1)
        w = int((1500 - ps) * 96 / 1500)
        if w > 0:
            oled.fill_rect(16, 51, w, 4, 1)
    else:
        bp, bc, ep, ec = st["btc_p"], st["btc_c"], st["eth_p"], st["eth_c"]
        oled.text("BTC:${}".format(bp if bp else "--"), 4, 21, 1)
        oled.text("24h:{}%".format(("+" if bc >= 0 else "") + str(bc) if bc is not None else "--"), 4, 31, 1)
        oled.hline(0, 41, 128, 1)
        oled.text("ETH:${}".format(ep if ep else "--"), 4, 45, 1)
        oled.text("24h:{}%".format(("+" if ec >= 0 else "") + str(ec) if ec is not None else "--"), 4, 55, 1)
    oled.show()
