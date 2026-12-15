"""블록체인 기반 농식품 이력 관리 시스템 v2 (Streamlit)"""
from datetime import date, timedelta
from io import BytesIO

import pandas as pd
import qrcode
import streamlit as st

import blockchain as bc

st.set_page_config(page_title="농식품 이력 관리", page_icon="🌱", layout="centered")

PAGES = ["① 참여자 입력", "② 소비자 조회", "③ 검증·변조 시연", "④ QR 코드"]
APP_URL = "https://foodchain-nrcirt8ubduewtorau6ekf.streamlit.app"


def make_qr(url: str) -> bytes:
    buf = BytesIO()
    qrcode.make(url).save(buf, format="PNG")
    return buf.getvalue()


def short(h: str) -> str:
    return f"{h[:8]}…{h[-6:]}"


def readings_df(readings: list) -> pd.DataFrame:
    return pd.DataFrame(readings).set_index("time")[["temp"]]


# ───────────── 사이드바: 역할 로그인 ─────────────
st.sidebar.title("🌱 농식품 이력 관리")
st.sidebar.caption(f"대상 식품: **{bc.FOOD['name']}**")

query_pid = st.query_params.get("product")
page = st.sidebar.radio("메뉴", PAGES, index=1 if query_pid else 0)

st.sidebar.divider()
role = st.sidebar.selectbox("접속 역할", ["소비자(조회 전용)"] + list(bc.ROLES))
authed = None
if role in bc.ROLES:
    pin = st.sidebar.text_input("PIN", type="password")
    if pin == bc.ROLES[role][1]:
        authed = role
        st.sidebar.success(f"{role} 로그인")
    elif pin:
        st.sidebar.error("PIN이 맞지 않습니다.")
    st.sidebar.caption("시연용 PIN: 생산자 1111 · 가공자 2222 · 운송자 3333 · 판매자 4444")

st.sidebar.divider()
c = bc.CRITERIA
st.sidebar.markdown(
    "**식품공학 기준**\n\n"
    f"- 가공 온도: {c['processing_temp'][0]}~{c['processing_temp'][1]} ℃\n"
    f"- 운송·보관·판매 평균: {c['cold_chain_temp'][0]}~{c['cold_chain_temp'][1]} ℃\n"
    f"- 순간 최고: {c['max_temp']} ℃ 이하\n"
    f"- 유통기한: 수확 후 {c['shelf_life_days']}일 이내"
)

chain = bc.load_chain()
logs = bc.load_logs()

# ═════════════ ① 참여자 입력 ═════════════
if page == PAGES[0]:
    st.header("참여자 이력 입력")
    st.caption(bc.FOOD["note"])

    if "flash" in st.session_state:
        kind, msg = st.session_state.pop("flash")
        getattr(st, kind)(msg)

    if not authed:
        st.info("왼쪽 사이드바에서 역할(생산자·가공자·운송자·판매자)을 고르고 PIN을 입력하세요.")
        st.stop()

    my_stage = bc.ROLES[authed][0]
    existing = bc.product_ids(chain)
    st.markdown(f"**{authed}** 담당 단계: {bc.STAGE_NAME[my_stage]}")

    if my_stage == "harvest":
        if "new_pid" not in st.session_state:
            st.session_state["new_pid"] = f"SB-{date.today():%Y%m%d}-{len(existing) + 1:03d}"
        pid = st.text_input("새 제품 번호", key="new_pid").strip()
    else:
        waiting = [p for p in existing if bc.next_stage(chain, p) == my_stage]
        if not waiting:
            prev = [n for s, n in bc.STAGES][[s for s, _ in bc.STAGES].index(my_stage) - 1]
            st.info(f"내 차례를 기다리는 제품이 없습니다. 앞 단계({prev})가 기록되면 여기에 나타납니다.")
            st.stop()
        pid = st.selectbox("내 차례인 제품", waiting)

    done = bc.done_stages(chain, pid)
    st.progress(len(done) / len(bc.STAGES), text=f"진행 {len(done)} / {len(bc.STAGES)} 단계")
    cols = st.columns(len(bc.STAGES))
    for col, (code, name) in zip(cols, bc.STAGES):
        col.markdown(("✅ " if code in done else "⬜ ") + name)

    st.divider()
    operator = st.text_input("기관명 (농장·업체)", placeholder="예: 논산 ○○농장")
    inputs, readings, key = {}, None, f"readings_{pid}_{my_stage}"

    if my_stage == "harvest":
        d = st.date_input("수확일", value=date.today(), max_value=date.today())
        inputs[bc.K_HARVEST] = d.isoformat()

    elif my_stage == "processing":
        inputs[bc.K_PROC] = st.number_input("가공(선별·세척·예냉) 온도 ℃", -10.0, 40.0, 3.0, 0.5)

    else:
        st.markdown("**📡 IoT 센서 (시뮬레이션)**")
        n = st.slider("측정 횟수 (10분 간격)", 6, 24, 12)
        base = st.number_input("기준 온도 ℃", -5.0, 20.0, 2.5, 0.5)
        spike = st.checkbox("중간에 온도 이탈 사고 포함")
        if st.button("센서 데이터 수집"):
            st.session_state[key] = bc.simulate_readings(n, base, spike)
        readings = st.session_state.get(key)
        if readings:
            st.line_chart(readings_df(readings))
            st.caption(f"{len(readings)}건 수집 · 원본은 별도 저장, 블록에는 해시와 요약만 기록됩니다.")
        if my_stage == "retail":
            hd = bc.harvest_date(chain, pid)
            limit = hd + timedelta(days=bc.CRITERIA["shelf_life_days"])
            d = st.date_input("유통기한", value=limit, min_value=hd)
            inputs[bc.K_EXPIRY] = d.isoformat()
            st.caption(f"수확일 {hd} · 권장 최대 유통기한 {limit} (넘기면 컨트랙트가 거부)")

    if st.button("블록에 기록", type="primary"):
        try:
            block = bc.submit(chain, logs, pid, authed, operator, inputs, readings)
        except bc.ContractError as e:
            st.error(f"⛔ 스마트컨트랙트가 거부했습니다: {e}")
        else:
            st.session_state.pop(key, None)
            st.session_state.pop("new_pid", None)
            if block.data["record"][bc.K_OK]:
                st.session_state["flash"] = ("success", f"블록 #{block.index} 기록 완료 · {short(block.hash)}")
            else:
                st.session_state["flash"] = (
                    "warning",
                    f"블록 #{block.index} 기록 완료 · 식품공학 기준을 벗어난 값이 있어 '기준 이탈'로 표시됩니다.",
                )
            st.rerun()

# ═════════════ ② 소비자 조회 ═════════════
elif page == PAGES[1]:
    st.header("제품 이력 조회")
    existing = bc.product_ids(chain)
    if not existing:
        st.info("등록된 제품이 없습니다.")
        st.stop()

    idx = existing.index(query_pid) if query_pid in existing else 0
    pid = st.selectbox("제품 번호", existing, index=idx)

    all_ok, results = bc.verify_chain(chain, logs)
    if all_ok:
        st.success("🔒 블록체인 검증 통과: 기록이 위·변조되지 않았습니다.")
    else:
        bad = [r["index"] for r in results if not r["ok"]]
        st.error(f"🚨 검증 실패: 블록 {bad} 에서 불일치가 발견되었습니다. 이 이력을 신뢰할 수 없습니다.")

    blocks = bc.product_blocks(chain, pid)
    status = {r["index"]: r for r in results}

    if len(blocks) == len(bc.STAGES):
        if all(b.data["record"][bc.K_OK] for b in blocks):
            st.success("🌱 전 단계 식품공학 기준 적합")
        else:
            st.warning("⚠️ 일부 단계에서 기준 이탈이 기록되었습니다.")

    for b in blocks:
        r = status[b.index]
        rec = b.data["record"]
        with st.container(border=True):
            st.markdown(
                f"**{bc.STAGE_NAME[b.data['stage']]}** · {b.data['role']} · 블록 #{b.index} "
                f"{'✅' if r['ok'] else '❌ 변조 의심'}"
            )
            for k, v in rec.items():
                if k == bc.K_OK:
                    st.write(f"- 식품공학 기준: {'✅ 적합' if v else '⚠️ 기준 이탈'}")
                elif k != bc.K_SHASH:
                    st.write(f"- {k}: **{v}**")
            st.caption(f"{b.data['operator']} · {b.timestamp}")

            ref = b.data.get("sensor_ref")
            if ref and ref in logs:
                with st.expander(f"센서 원본 보기 · 원본↔해시 {'✅ 일치' if r['sensor_ok'] else '❌ 불일치'}"):
                    st.line_chart(readings_df(logs[ref]))
            with st.expander("해시 정보"):
                lines = f"이전 해시: {b.previous_hash}\n현재 해시: {b.hash}"
                if bc.K_SHASH in rec:
                    lines += f"\n센서 해시: {rec[bc.K_SHASH]}"
                st.code(lines, language="text")

    missing = [n for c_, n in bc.STAGES if c_ not in bc.done_stages(chain, pid)]
    if missing:
        st.info("아직 기록되지 않은 단계: " + ", ".join(missing))

# ═════════════ ③ 검증·변조 시연 ═════════════
elif page == PAGES[2]:
    st.header("검증 및 변조 시연")
    st.caption("기록값이나 센서 원본을 몰래 바꾸면 검증이 어떻게 실패하는지 보여 줍니다.")

    all_ok, results = bc.verify_chain(chain, logs)
    (st.success if all_ok else st.error)("현재 체인 상태: " + ("정상" if all_ok else "변조 감지됨"))

    df = pd.DataFrame(
        [
            {
                "블록": b.index,
                "제품": b.data.get("product_id", "(제네시스)"),
                "단계": bc.STAGE_NAME.get(b.data.get("stage"), "-"),
                "내용↔해시": "✅" if r["hash_ok"] else "❌",
                "이전 해시 연결": "✅" if r["link_ok"] else "❌",
                "센서 원본↔해시": ("✅" if r["sensor_ok"] else "❌") if b.data.get("sensor_ref") else "-",
                "현재 해시": short(b.hash),
            }
            for b, r in zip(chain, results)
        ]
    )
    st.dataframe(df, hide_index=True, use_container_width=True)

    st.subheader("🧪 변조하기")
    targets = [b for b in chain if b.index > 0]
    if not targets:
        st.info("변조할 블록이 없습니다. 먼저 이력을 입력하세요.")
    else:
        what = st.radio("변조 대상", ["블록 기록값", "센서 원본 값"], horizontal=True)

        if what == "블록 기록값":
            pick = st.selectbox(
                "변조할 블록",
                targets,
                format_func=lambda b: f"#{b.index} · {b.data['product_id']} · {bc.STAGE_NAME[b.data['stage']]}",
            )
            keys = [k for k in pick.data["record"] if k not in (bc.K_OK, bc.K_SHASH)]
            key = st.selectbox("바꿀 항목", keys)
            cur = pick.data["record"][key]
            new_val = st.text_input("바꿀 값", value="9.0" if isinstance(cur, (int, float)) else "2099-12-31")
            rehash = st.checkbox("공격자가 해당 블록 해시까지 다시 계산한 경우로 시연")
            if st.button("값 변조 실행", type="primary"):
                value = float(new_val) if isinstance(cur, (int, float)) else new_val
                bc.tamper_block(chain, logs, pick.index, key, value, rehash=rehash)
                st.rerun()
            st.caption(
                "기본 변조는 내용과 해시가 어긋나 그 블록이 바로 실패합니다. 해시까지 다시 계산하면 "
                "그 블록은 통과하지만 다음 블록의 '이전 해시'와 달라져 연쇄적으로 실패합니다. "
                "(마지막 블록이면 이 방식만으로는 잡히지 않아, 실제 시스템은 최신 해시를 외부에 공개·분산 저장합니다.)"
            )
        else:
            sensor_blocks = [b for b in targets if b.data.get("sensor_ref")]
            if not sensor_blocks:
                st.info("센서 기록이 있는 블록이 없습니다. 운송·판매 단계를 먼저 입력하세요.")
            else:
                pick = st.selectbox(
                    "센서 기록 블록",
                    sensor_blocks,
                    format_func=lambda b: f"#{b.index} · {b.data['product_id']} · {bc.STAGE_NAME[b.data['stage']]}",
                )
                ref = pick.data["sensor_ref"]
                n = len(logs[ref])
                i = st.number_input("바꿀 측정 순번 (0부터)", 0, n - 1, 0)
                t = st.number_input("바꿀 온도 ℃", -20.0, 50.0, 2.0, 0.1)
                if st.button("센서 원본 변조 실행", type="primary"):
                    bc.tamper_sensor(chain, logs, ref, int(i), float(t))
                    st.rerun()
                st.caption("블록의 해시는 그대로이므로 체인 연결은 정상이지만, 센서 원본이 기록된 해시와 달라져 검증에 실패합니다.")

        if st.button("원상 복구", disabled=not bc.has_backup()):
            bc.restore_all()
            st.rerun()

# ═════════════ ④ QR 코드 ═════════════
else:
    st.header("제품 QR 코드")
    existing = bc.product_ids(chain)
    if not existing:
        st.info("등록된 제품이 없습니다.")
        st.stop()

    pid = st.selectbox("제품 번호", existing)
    base_url = st.text_input("앱 접속 주소", value=APP_URL).rstrip("/")
    url = f"{base_url}/?product={pid}"
    png = make_qr(url)
    st.image(png, width=260, caption=url)
    st.download_button("QR 이미지 저장 (PNG)", png, file_name=f"{pid}.png", mime="image/png")
    st.caption("QR을 스캔하면 '② 소비자 조회' 화면이 해당 제품으로 바로 열립니다.")
