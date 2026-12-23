const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../ops/provisioning/andy-ops-panel/orchestrator.js"), "utf8");
const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures/orchestrator-mgmt-state-v1.json"), "utf8"));

class Element {
  constructor() {
    this.children = []; this.textContent = ""; this.className = "";
    this.classList = {contains: () => true}; this.listeners = {};
  }
  append(...items) {this.children.push(...items);}
  replaceChildren() {this.children = [];}
  addEventListener(event, callback) {this.listeners[event] = callback;}
}
const flatten = element => [element.textContent, ...element.children.flatMap(flatten)].join(" ");

test("queue-only observation renders unknown runtime, historical receipt, and expiry", async () => {
  const original = "2029-12-30T12:00:00+00:00";
  const data = {...fixture, status:"fresh", observation_scope:"queue_only", mode:"inactive",
    health:"unknown", running_count:null, pending_reconciliation_count:null,
    running:null, last_return:null, historical_return:{issue:900001,sha:"a".repeat(40),
      at:original,source_observed_at:original,duration_seconds:4,outcome:"ok",tokens:{input_tokens:25}}};
  let now = Date.parse(data.observed_at) + 1000;
  class Clock extends Date {static now() {return now;}}
  const root = new Element(), tab = new Element(), timers = [];
  const context = vm.createContext({
    document:{getElementById:()=>root,querySelector:()=>tab,createElement:()=>new Element()},
    Node:Element,Date:Clock,AbortController,setTimeout:()=>0,clearTimeout:()=>{},
    window:{setInterval:(callback,ms)=>timers.push([callback,ms])},
    fetch:async (url,options)=>{
      assert.equal(url,"/api/orchestrator/state");
      assert.equal(options.method,undefined);
      assert.equal(options.credentials,"same-origin");
      return {ok:true,json:async()=>data};
    },
  });
  vm.runInContext(source,context);
  await tab.listeners.click();
  const rendered = flatten(root);
  assert.match(rendered,/Coleta pontual da fila GitHub/);
  assert.match(rendered,/Desconhecido/);
  assert.match(rendered,/Recibo histórico — não é execução atual/);
  assert.match(rendered,/#900001/);
  assert.match(rendered,/Entrada: 25/);
  assert.doesNotMatch(rendered,/null \/ 1|Nenhuma sessão ativa observada/);
  now = Date.parse(data.valid_until) + 1;
  timers.find(timer=>timer[1]===1000)[0]();
  assert.match(flatten(root),/Dados expirados/);
  assert.doesNotMatch(flatten(root),/#900001|Entrada: 25/);
});
