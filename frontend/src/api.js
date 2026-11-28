const j = async (url, opt) => {
  const r = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...opt,
  });
  return r.json();
};

const post = (url, body) => j(url, { method: "POST", body: JSON.stringify(body ?? {}) });

export const api = {
  health: () => j("/api/健康"),
  firmwares: () => j("/api/固件"),
  advanceVerify: (id) => j(`/api/固件/${id}/推进校验`, { method: "POST" }),
  boards: () => j("/api/板卡"),
  slots: () => j("/api/闪槽"),
  orders: () => j("/api/写闪单"),
  createOrder: (body) => j("/api/写闪单", { method: "POST", body: JSON.stringify(body) }),
  closeOrder: (id) => j(`/api/写闪单/${id}/收口`, { method: "POST" }),
  boot: () => j("/api/启动链"),
  // 切槽与打红都带 base_epoch：同板上撞时靠它认出「我这笔是迟到的」，
  // 胜负由服务端按「切槽压住打红」一臂判定，前端不再自行算状态。
  switchSlot: (body) => post("/api/启动链/切槽", body),
  setBootColor: (boardId, body) => post(`/api/启动链/${boardId}/探针色`, body),
  receipts: (boardId, limit = 20) => j(`/api/启动链/${boardId}/回执?limit=${limit}`),
  closeGap: (boardId, note) => post(`/api/启动链/${boardId}/缺口关闭`, { note }),
  rollbackHalf: (boardId) => post(`/api/启动链/${boardId}/回滚半截`),
  policy: () => j("/api/回退拨"),
  setPolicy: (body) => j("/api/回退拨", { method: "POST", body: JSON.stringify(body) }),
  align: () => j("/api/校验"),
  settings: () => j("/api/板规"),
  events: () => j("/api/事件"),
};
