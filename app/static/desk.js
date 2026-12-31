const $ = id => document.getElementById(id);
const states = {pending:"待审批", clarify:"待补充", submitted:"已提交", done:"已完成", cancelled:"已取消", expired:"已过期"};
let token = "", current = null, retry = null, busy = false;

async function call(path, body) {
  const headers = {"Content-Type":"application/json"};
  if (token) headers.Authorization = "Bearer " + token;
  const res = await fetch(path,{method:body ? "POST" : "GET",headers,body:JSON.stringify(body),cache:"no-store"});
  const data = await res.json();
  if (!res.ok) {
    if (res.status === 401) clearDesk();
    const d = data.detail;
    throw new Error(d?.message ? d.message + " " + d.trace_id : d);
  }
  return data;
}

// 同一时刻只处理一个操作，避免切换坐席后显示旧请求的响应。
async function run(action) {
  if (busy) return;
  busy = true;
  $("error").textContent = "";
  document.querySelectorAll("button,input,select").forEach(el => el.disabled = true);
  try { await action(); }
  catch (e) { $($("login").hidden ? "error" : "loginStatus").textContent = e.message; }
  finally {
    busy = false;
    document.querySelectorAll("button,input,select").forEach(el => el.disabled = false);
  }
}

function show(a) {
  current = a;
  retry = null;
  $("question").value = "";
  $("mode").textContent = a?.state === "clarify" ? "补充当前任务 · " + a.task_id.slice(0,8) : "新任务";
  $("answer").textContent = a ? states[a.state] + " ｜ " + a.answer : "请输入问题。";
  $("sources").hidden = !a?.sources?.length;
  $("sources").textContent = (a?.sources || []).map(x => x.source + " · 相似度 " + x.score + "\n" + x.text).join("\n\n");
  $("confirm").hidden = a?.state !== "pending" || !a.proposal_id;
  $("cancel").hidden = !["pending","clarify"].includes(a?.state);
  $("trace").textContent = a ? JSON.stringify({trace_id:a.trace_id,langfuse_trace_id:a.langfuse_trace_id,
    model:a.model,intent:a.intent,usage:a.usage},null,2) : "等待请求";
}

function clearDesk() {
  token = "";
  show(null);
  $("workspace").hidden = $("desk").hidden = true;
  $("login").hidden = false;
  for (const id of ["tasks","tickets","me","connection"]) $(id).textContent = "";
  $("password").value = "";
}

async function resume(id) {
  const task = await call("/api/tasks/" + id);
  show(task.response);
}

async function refresh() {
  const list = await call("/api/tasks");
  $("tasks").replaceChildren();
  for (const task of list) {
    const b = document.createElement("button");
    b.disabled = busy;
    b.textContent = states[task.state] + " · " + task.id.slice(0,8) + " ｜ " + task.response.answer.slice(0,24);
    b.onclick = () => run(() => resume(task.id));
    $("tasks").append(b);
  }
  const tickets = await call("/api/tickets");
  $("tickets").textContent = tickets.map(t => t.order_code + " · " + t.issue + " ｜ " + t.id).join("\n") || "暂无工单";
}

$("loginForm").onsubmit = e => {
  e.preventDefault();
  run(async () => {
    const result = await call("/api/login",{user_id:$("seat").value,password:$("password").value});
    $("password").value = "";
    token = result.access_token;
    const m = await call("/api/me"), h = await call("/health");
    $("me").textContent = m.store_id + " / " + m.user_id + " · " + m.model;
    $("connection").textContent = "政策索引 " + (h.policy_indexed ? "已就绪" : "未就绪，请执行索引命令")
      + " ｜ Langfuse " + (h.langfuse_configured ? "已配置，待核实收集" : "未配置");
    $("login").hidden = true;
    $("workspace").hidden = $("desk").hidden = false;
    await refresh();
  });
};
$("logout").onclick = () => run(async () => {
  try { await call("/api/logout",{}); } finally { clearDesk(); }
});

async function ask(question, fresh=false) {
  const body = {question};
  if (!fresh && current?.state === "clarify") Object.assign(body,{task_id:current.task_id,revision:current.revision});
  const key = JSON.stringify(body);
  if (retry?.key !== key) retry = {key,id:crypto.randomUUID().replaceAll("-","")};
  $("confirm").hidden = $("cancel").hidden = $("sources").hidden = true;
  $("answer").textContent = "请求处理中……";
  try {
    show(await call("/api/ask",{...body,request_id:retry.id}));
  } catch (e) {
    $("answer").textContent = "未获得结果。可重发相同问题，或刷新后选择最近任务。";
    throw e;
  }
  await refresh();
}

$("form").onsubmit = e => { e.preventDefault(); run(() => ask($("question").value)); };
document.querySelectorAll("[data-q]").forEach(b => b.onclick = () => run(() => ask(b.dataset.q,true)));
$("reset").onclick = () => show(null);
$("refresh").onclick = () => run(refresh);
$("cancel").onclick = () => run(async () => {
  await call("/api/tasks/" + current.task_id + "/cancel",{});
  await resume(current.task_id);
  await refresh();
});
$("confirm").onclick = () => run(async () => {
  const a = await call("/api/confirm",{proposal_id:current.proposal_id,confirm:true});
  await resume(current.task_id);
  $("trace").textContent += "\n审批 " + a.trace_id + " ｜ " + (a.langfuse_trace_id || "未配置 Langfuse");
  await refresh();
});
