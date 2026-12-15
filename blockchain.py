"""농식품 이력 관리 블록체인 v2 (표준 라이브러리만 사용)

그림 구조 반영:
  ① 참여자(생산자·가공자·운송자·판매자)  ② 입력·수집(앱+스마트컨트랙트 / IoT 센서)
  ③ 블록체인(해시 연결)                    ④ 소비자(QR 조회)
"""
import hashlib
import json
import os
import random
import shutil
from dataclasses import dataclass, asdict, field
from datetime import date, datetime, timedelta

GENESIS_PREV = "0" * 64
CHAIN_FILE = "chain_v2.json"
SENSOR_FILE = "sensor_logs_v2.json"
BACKUP_FILE = "chain_v2_backup.json"
SENSOR_BACKUP = "sensor_v2_backup.json"

FOOD = {
    "name": "설향 딸기(생과)",
    "note": "수확 후 호흡·수분 손실이 빨라 예냉과 저온 유통이 품질을 좌우하는 과채류",
}

# ───────────── 식품공학 기준 ─────────────
CRITERIA = {
    "processing_temp": (0.0, 5.0),   # 가공(선별·세척·예냉) 품온 ℃
    "cold_chain_temp": (0.0, 5.0),   # 운송·보관·판매 평균 온도 허용 범위 ℃
    "max_temp": 8.0,                 # 순간 최고 온도 허용 한도 ℃
    "shelf_life_days": 7,            # 수확일 기준 최대 유통기한(일)
}

# ───────────── 참여자와 단계 ─────────────
STAGES = [
    ("harvest", "① 수확"),
    ("processing", "② 가공"),
    ("transport", "③ 운송·보관"),
    ("retail", "④ 판매"),
]
STAGE_NAME = dict(STAGES)
SENSOR_STAGES = {"transport", "retail"}  # IoT 센서로 수집하는 단계

# 역할: (담당 단계, 시연용 PIN)
ROLES = {
    "생산자": ("harvest", "1111"),
    "가공자": ("processing", "2222"),
    "운송자": ("transport", "3333"),
    "판매자": ("retail", "4444"),
}
STAGE_ROLE = {stage: role for role, (stage, _) in ROLES.items()}

# 기록 항목 이름
K_HARVEST = "수확일"
K_PROC = "가공 온도(℃)"
K_AVG = "평균 온도(℃)"
K_MAX = "최고 온도(℃)"
K_MIN = "최저 온도(℃)"
K_N = "측정 횟수"
K_SHASH = "센서 해시"
K_EXPIRY = "유통기한"
K_OK = "기준 적합"


# ───────────── 블록 구조 ─────────────
@dataclass
class Block:
    index: int
    timestamp: str
    data: dict
    previous_hash: str
    hash: str = field(default="")

    def compute_hash(self) -> str:
        payload = json.dumps(
            {
                "index": self.index,
                "timestamp": self.timestamp,
                "data": self.data,
                "previous_hash": self.previous_hash,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def seal(self) -> "Block":
        self.hash = self.compute_hash()
        return self

    def to_dict(self) -> dict:
        return asdict(self)


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def create_genesis() -> Block:
    return Block(0, now(), {"type": "genesis", "food": FOOD["name"]}, GENESIS_PREV).seal()


def add_block(chain: list, data: dict) -> Block:
    block = Block(len(chain), now(), data, chain[-1].hash).seal()
    chain.append(block)
    return block


# ───────────── 저장/불러오기 ─────────────
def load_chain(path: str = CHAIN_FILE) -> list:
    if not os.path.exists(path):
        chain = [create_genesis()]
        save_chain(chain, path)
        return chain
    with open(path, encoding="utf-8") as f:
        return [Block(**d) for d in json.load(f)]


def save_chain(chain: list, path: str = CHAIN_FILE) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump([b.to_dict() for b in chain], f, ensure_ascii=False, indent=2)


def load_logs(path: str = SENSOR_FILE) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_logs(logs: dict, path: str = SENSOR_FILE) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(logs, f, ensure_ascii=False, indent=2)


# ───────────── IoT 센서 (시뮬레이션) ─────────────
def simulate_readings(n: int = 12, base: float = 2.5, spike: bool = False, seed=None) -> list:
    """10분 간격 온습도 측정값. spike=True 이면 중간에 온도 이탈 사고를 넣는다."""
    rnd = random.Random(seed)
    start = datetime.now() - timedelta(minutes=10 * n)
    out = []
    for i in range(n):
        t = base + rnd.uniform(-0.6, 0.6)
        if spike and n // 2 <= i < n // 2 + 3:
            t += rnd.uniform(6.5, 8.0)
        out.append(
            {
                "time": (start + timedelta(minutes=10 * i)).isoformat(timespec="minutes"),
                "temp": round(t, 1),
                "humidity": round(rnd.uniform(86, 92)),
            }
        )
    return out


def hash_readings(readings: list) -> str:
    payload = json.dumps(readings, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def summarize(readings: list) -> dict:
    temps = [r["temp"] for r in readings]
    return {
        K_AVG: round(sum(temps) / len(temps), 2),
        K_MAX: max(temps),
        K_MIN: min(temps),
        K_N: len(temps),
    }


# ───────────── 조회 도우미 ─────────────
def product_blocks(chain: list, product_id: str) -> list:
    return [b for b in chain if b.data.get("product_id") == product_id]


def product_ids(chain: list) -> list:
    seen = []
    for b in chain:
        pid = b.data.get("product_id")
        if pid and pid not in seen:
            seen.append(pid)
    return seen


def done_stages(chain: list, product_id: str) -> list:
    return [b.data["stage"] for b in product_blocks(chain, product_id)]


def next_stage(chain: list, product_id: str):
    done = done_stages(chain, product_id)
    for code, _ in STAGES:
        if code not in done:
            return code
    return None


def harvest_date(chain: list, product_id: str):
    for b in product_blocks(chain, product_id):
        if b.data["stage"] == "harvest":
            return date.fromisoformat(b.data["record"][K_HARVEST])
    return None


# ───────────── 스마트컨트랙트 (규칙 자동 실행) ─────────────
class ContractError(Exception):
    """컨트랙트 규칙 위반: 블록이 기록되지 않는다."""


def submit(chain: list, logs: dict, pid: str, role: str, operator: str,
           inputs: dict, readings=None) -> Block:
    """역할·순서·값을 검사하고 통과하면 블록을 기록한다.

    거부(ContractError): 권한 없음, 단계 순서 위반, 센서 데이터 없음, 유통기한 규칙 위반
    표시(기준 적합=False): 온도 기준 이탈 (현실의 측정값은 거부할 수 없으므로 기록하고 표시)
    """
    if role not in ROLES:
        raise ContractError("권한이 없는 역할입니다.")
    if not pid:
        raise ContractError("제품 번호가 비어 있습니다.")
    stage = ROLES[role][0]

    expected = next_stage(chain, pid)
    if expected is None:
        raise ContractError("이미 모든 단계가 기록된 제품입니다.")
    if expected != stage:
        raise ContractError(
            f"지금은 '{STAGE_NAME[expected]}' 차례이며 {STAGE_ROLE[expected]}만 입력할 수 있습니다."
        )

    record = dict(inputs)
    ok = True
    ref = None

    if stage == "processing":
        lo, hi = CRITERIA["processing_temp"]
        ok = lo <= record[K_PROC] <= hi

    if stage in SENSOR_STAGES:
        if not readings:
            raise ContractError("센서 데이터가 없습니다. 먼저 센서 데이터를 수집하세요.")
        summary = summarize(readings)
        lo, hi = CRITERIA["cold_chain_temp"]
        ok = lo <= summary[K_AVG] <= hi and summary[K_MAX] <= CRITERIA["max_temp"]
        record.update(summary)
        record[K_SHASH] = hash_readings(readings)  # 온체인에는 해시만 저장
        ref = f"{pid}:{stage}"

    if stage == "retail":
        hd = harvest_date(chain, pid)
        exp = date.fromisoformat(record[K_EXPIRY])
        limit = hd + timedelta(days=CRITERIA["shelf_life_days"])
        if exp < hd:
            raise ContractError("유통기한이 수확일보다 빠를 수 없습니다.")
        if exp > limit:
            raise ContractError(
                f"유통기한은 수확 후 {CRITERIA['shelf_life_days']}일({limit}) 이내여야 합니다."
            )

    record[K_OK] = ok
    data = {
        "product_id": pid,
        "stage": stage,
        "role": role,
        "operator": operator or "미입력",
        "record": record,
    }
    if ref:
        data["sensor_ref"] = ref
        logs[ref] = readings  # 원본은 오프체인(별도 파일)
        save_logs(logs)

    block = add_block(chain, data)
    save_chain(chain)
    return block


# ───────────── 검증 ─────────────
def verify_chain(chain: list, logs: dict = None):
    """블록별 검사: 내용↔해시, 이전 해시 연결, 센서 원본↔기록된 센서 해시."""
    logs = logs or {}
    results = []
    for i, b in enumerate(chain):
        hash_ok = b.hash == b.compute_hash()
        expected_prev = GENESIS_PREV if i == 0 else chain[i - 1].hash
        link_ok = b.previous_hash == expected_prev and b.index == i
        sensor_ok = True
        ref = b.data.get("sensor_ref")
        if ref:
            sensor_ok = ref in logs and hash_readings(logs[ref]) == b.data["record"].get(K_SHASH)
        results.append(
            {
                "index": i,
                "hash_ok": hash_ok,
                "link_ok": link_ok,
                "sensor_ok": sensor_ok,
                "ok": hash_ok and link_ok and sensor_ok,
            }
        )
    return all(r["ok"] for r in results), results


# ───────────── 시연용 변조 ─────────────
def backup_all(chain: list, logs: dict) -> None:
    if not os.path.exists(BACKUP_FILE):
        save_chain(chain, BACKUP_FILE)
        save_logs(logs, SENSOR_BACKUP)


def has_backup() -> bool:
    return os.path.exists(BACKUP_FILE)


def restore_all() -> None:
    if os.path.exists(BACKUP_FILE):
        shutil.copyfile(BACKUP_FILE, CHAIN_FILE)
        os.remove(BACKUP_FILE)
    if os.path.exists(SENSOR_BACKUP):
        shutil.copyfile(SENSOR_BACKUP, SENSOR_FILE)
        os.remove(SENSOR_BACKUP)


def tamper_block(chain: list, logs: dict, index: int, key: str, value, rehash: bool = False) -> None:
    """블록 기록값 변조. rehash=True면 그 블록 해시까지 다시 계산한 공격자 시나리오."""
    backup_all(chain, logs)
    block = chain[index]
    block.data["record"][key] = value
    if rehash:
        block.hash = block.compute_hash()
    save_chain(chain)


def tamper_sensor(chain: list, logs: dict, ref: str, idx: int, temp: float) -> None:
    """오프체인 센서 원본 변조. 블록에 기록된 해시와 달라져 검증에 실패한다."""
    backup_all(chain, logs)
    logs[ref][idx]["temp"] = temp
    save_logs(logs)
