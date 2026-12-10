/* 九牧 ZD6260 BLE 协议（bleProtocol=0）—— 浏览器/Node 通用实现
 * 帧: F3 F4 LEN SRC DST CMD DATA... SUM FC
 * SUM = sum(bytes[2..n-3]) & 0xFF
 */
(function (root) {
  const SERVICE_UUID = '0000ffe0-0000-1000-8000-00805f9b34fb';
  const CHAR_UUID = '0000ffe1-0000-1000-8000-00805f9b34fb';
  const ADDR_BLE = 0x92, ADDR_TOILET = 0x21, ADDR_BROAD = 0x00, TAIL = 0xfc;

  const ORDER = {
    STOP: 0x00, AUTO_TEMP: 0x02, DRY: 0x04, AUTO_WOMAN: 0x07, HIP: 0x08,
    NOZZLE_CLEAN: 0x09, DEFECATION: 0x0a, WOMAN: 0x0b, AUTO_HIP: 0x0c,
    FLUSH_LARGE: 0x0e, FLUSH_SMALL: 0x0f, COVER_CLOSE: 0x10, COVER_OPEN: 0x11,
    COVER_RING_OPEN: 0x13, PARAMS: 0x19,
  };

  const CLEAN_MODE = {
    0: '待机', 101: '臀洗', 102: '妇洗', 103: '暖风烘干', 104: '助便洗',
    105: '自动臀洗', 106: '自动妇洗', 107: '喷嘴清洁', 108: '更换喷嘴',
    109: '舒适坐浴', 110: '红光/蓝光', 111: '柔雾洗',
  };

  const LEVELS = {
    seat_temp: ['常温', '最低', '偏低', '标准', '偏高', '最高'],
    water_temp: ['常温', '最低', '偏低', '标准', '偏高', '最高'],
    air_temp: ['常温', '低', '标准', '高'],
    hip_pressure: ['最弱', '偏弱', '标准', '偏强', '最强'],
    woman_pressure: ['最弱', '偏弱', '标准', '偏强', '最强'],
    hip_nozzle: ['最后', '偏后', '标准', '偏前', '最前'],
    woman_nozzle: ['最后', '偏后', '标准', '偏前', '最前'],
    wide_wash: ['1 档', '2 档', '3 档', '4 档', '5 档'],
  };
  const LEVEL_BASE = {
    seat_temp: 0, water_temp: 0, air_temp: 0,
    hip_pressure: 1, woman_pressure: 1, hip_nozzle: 1, woman_nozzle: 1, wide_wash: 1,
  };

  function buildFrame(cmd, data, dst) {
    data = data || [];
    dst = dst === undefined ? ADDR_TOILET : dst;
    const f = [0xf3, 0xf4, 0x00, ADDR_BLE, dst, cmd, ...data];
    f[2] = f.length - 2;
    let sum = 0;
    for (let i = 2; i < f.length; i++) sum += f[i];
    f.push(sum & 0xff, TAIL);
    return Uint8Array.from(f);
  }

  function isValid(bytes) {
    if (bytes.length < 7) return false;
    if (bytes[0] !== 0xf3 || bytes[1] !== 0xf4 || bytes[bytes.length - 1] !== 0xfc) return false;
    if (bytes[2] !== bytes.length - 4) return false;
    let sum = 0;
    for (let i = 2; i < bytes.length - 2; i++) sum += bytes[i];
    return (sum & 0xff) === bytes[bytes.length - 2];
  }

  const QUERY_STATE = buildFrame(0xe2, [0, 0, 0, 0], ADDR_BROAD);
  const QUERY_FILTER = buildFrame(0xe7, [0, 0, 0, 0]);
  const QUERY_TIMER = buildFrame(0xc2, [0, 0, 0, 0]);

  const bit = (v, n) => (v >> n) & 1;

  /* 状态机：把多帧合成一个 state 对象 */
  function newState() {
    return {
      water_temp: 0, seat_temp: 0, air_temp: 0,
      hip_nozzle: 1, hip_pressure: 1, woman_nozzle: 1, woman_pressure: 1,
      wide_wash: 1, wind_speed: 1,
      auto_cover: 0, auto_flush: 0, gesture: 0, night_light: 0, light_sensor: 0,
      power_save: 0, is_latest_woman: 0,
      foot_sensor: 0, pre_wetting: 0, close_cover_flush: 0, auto_temp: 0,
      on_seat: 0, cover_open: 0, ring_open: 0, cover_running: 0, ring_running: 0,
      flush_small: 0, flush_large: 0, work_mode: 0, remain_time: 0,
      filter_level: null, active: null, faults: {}, seen: {},
    };
  }

  function applyFA(f, st) {
    if (f.length < 16) return false;
    const b6 = f[6], b7 = f[7], b8 = f[8], b9 = f[9];
    st.auto_cover = bit(b6, 3); st.water_temp = (b6 >> 4) & 7; st.auto_flush = bit(b6, 1);
    st.power_save = bit(b7, 7); st.hip_nozzle = (b7 >> 4) & 7; st.seat_temp = b7 & 7;
    st.light_sensor = bit(b8, 7); st.hip_pressure = (b8 >> 4) & 7; st.air_temp = b8 & 7;
    st.woman_pressure = (b9 >> 4) & 15; st.woman_nozzle = b9 & 15;
    st.close_cover_flush = bit(f[10], 1);
    st.flush_small = bit(f[10], 2); st.flush_large = bit(f[10], 3);
    st.wind_speed = (f[10] >> 4) & 7;
    st.auto_temp = bit(f[11], 3);
    st.filter_low = bit(f[12], 1); st.pre_wetting = bit(f[12], 5);
    st.wide_wash = f[13] & 7; st.foot_sensor = bit(f[13], 5);
    if (st.filter_low) st.faults.filter_low = 1;
    st.seen.FA = 1;
    return true;
  }

  function applyE2(f, st) {
    if (f.length < 10) return false;
    st.water_temp = (f[6] >> 4) & 7; st.auto_cover = bit(f[6], 3);
    st.gesture = bit(f[6], 2); st.auto_flush = bit(f[6], 1); st.night_light = bit(f[6], 0);
    st.hip_nozzle = (f[7] >> 4) & 7; st.seat_temp = f[7] & 15;
    st.light_sensor = bit(f[8], 7); st.hip_pressure = (f[8] >> 4) & 7; st.air_temp = f[8] & 7;
    st.woman_pressure = (f[9] >> 4) & 7; st.woman_nozzle = f[9] & 7;
    st.seen.E2 = 1;
    return true;
  }

  function applyE9(f, st) {
    if (f.length < 12) return false;
    const b6 = f[6], b7 = f[7], b8 = f[8], b10 = f[10];
    st.on_seat = bit(b6, 7);
    const faults = {
      inlet_sensor: bit(b7, 0), outlet_sensor: bit(b7, 2),
      flow_abnormal: bit(b7, 3) || bit(b7, 6), inlet_over_temp: bit(b7, 4),
      outlet_over_temp: bit(b7, 5), water_shortage: bit(b7, 7),
      ambient_sensor: bit(b8, 0), seat_temp_error: bit(b8, 1), seat_temp_over: bit(b8, 5),
    };
    st.faults = Object.fromEntries(Object.entries(faults).filter(([, v]) => v));
    const code = f[9], isAuto = bit(b10, 3);
    st.is_latest_woman = (code >> 6) & 1;
    const special = { 1: 0, 2: 0, 3: 107, 131: 108, 16: 103, 144: 103 };
    if (code in special) st.work_mode = special[code];
    else if (bit(b10, 5)) st.work_mode = 104;
    else if ((code >> 5) & 1) st.work_mode = isAuto ? 105 : 101;
    else if ((code >> 6) & 1) st.work_mode = isAuto ? 106 : 102;
    st.seen.E9 = 1;
    return true;
  }

  function applyEA(f, st) {
    if (f.length < 9) return false;
    st.ring_open = bit(f[6], 1); st.cover_open = bit(f[6], 3);
    st.ring_running = bit(f[6], 5); st.cover_running = bit(f[6], 6);
    st.seen.EA = 1;
    return true;
  }

  function applyC2(f, st) {
    if (f.length < 11) return false;
    st.remain_time = f[8] + 256 * f[9];
    st.seen.C2 = 1;
    return true;
  }

  function applyE7(f, st) {
    if (f.length < 10) return false;
    const hours = (((f[9] & 0xc0) >> 6) << 8) | f[8];
    const used = 60 * hours + (f[9] & 0x3f);
    st.filter_level = Math.round(Math.max(0, Math.min(100, (100 * (13980 - used)) / 13980)) * 10) / 10;
    st.seen.E7 = 1;
    return true;
  }

  function applyED(f, st) {
    if (f.length < 8) return false;
    st.active = f[7] === 1;
    st.seen.ED = 1;
    return true;
  }

  const PARSERS = { 0xfa: applyFA, 0xe9: applyE9, 0xe2: applyE2, 0xea: applyEA, 0xc2: applyC2, 0xe7: applyE7, 0xed: applyED };
  const NAMES = { 0xfa: 'FA', 0xe9: 'E9', 0xe2: 'E2', 0xea: 'EA', 0xc2: 'C2', 0xe7: 'E7', 0xed: 'ED', 0xec: 'EC', 0x20: '20' };

  /* 返回 {ok, name, echo, ignored, why} */
  function applyFrame(st, bytes) {
    const u8 = bytes instanceof Uint8Array ? bytes : Uint8Array.from(bytes);
    if (!isValid(u8)) return { ok: false, name: null, why: '校验失败' };
    if (u8[3] === ADDR_BLE) return { ok: true, name: 'ECHO', echo: true };
    if (u8[3] !== ADDR_TOILET) return { ok: true, name: null, ignored: true };
    const cmd = u8[5];
    const parser = PARSERS[cmd];
    if (!parser) return { ok: true, name: NAMES[cmd] || cmd.toString(16), ignored: true };
    return { ok: parser(u8, st), name: NAMES[cmd] || cmd.toString(16), applied: true };
  }

  function paramData(st, woman) {
    if (woman === undefined || woman === null) woman = st.is_latest_woman;
    const nozzle = woman ? st.woman_nozzle : st.hip_nozzle;
    const pressure = woman ? st.woman_pressure : st.hip_pressure;
    const b6 = ((st.water_temp & 0xf) << 4) | (st.auto_cover << 3) | (st.gesture << 2) | (st.auto_flush << 1) | st.night_light;
    const b7 = (st.power_save << 7) | ((nozzle & 7) << 4) | (st.seat_temp & 0xf);
    const b8 = (st.light_sensor << 7) | ((pressure & 7) << 4) | (st.air_temp & 7);
    const b9 = (st.wide_wash & 0xf) << 4;
    const b11 = (st.wind_speed & 0xf) << 4;
    return [b6, b7, b8, b9, 0x00, b11, 0, 0, 0, 0, 0];
  }

  function actionFrame(st, order) {
    let woman = null;
    if (order === ORDER.AUTO_WOMAN || order === ORDER.WOMAN) woman = 1;
    else if ([ORDER.HIP, ORDER.AUTO_HIP, ORDER.STOP, ORDER.FLUSH_LARGE, ORDER.FLUSH_SMALL,
      ORDER.NOZZLE_CLEAN, ORDER.DEFECATION, ORDER.COVER_CLOSE, ORDER.COVER_OPEN,
      ORDER.COVER_RING_OPEN].includes(order)) woman = 0;
    return buildFrame(order, paramData(st, woman));
  }

  const paramFrame = (st) => buildFrame(ORDER.PARAMS, paramData(st));

  function hex(bytes) {
    return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
  }

  const api = {
    SERVICE_UUID, CHAR_UUID, ORDER, CLEAN_MODE, LEVELS, LEVEL_BASE,
    buildFrame, isValid, QUERY_STATE, QUERY_FILTER, QUERY_TIMER,
    newState, applyFrame, actionFrame, paramFrame, hex,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.JomooProto = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
