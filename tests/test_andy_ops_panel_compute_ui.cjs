const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");
const root = path.join(__dirname, "../ops/provisioning/andy-ops-panel");
const source = fs.readFileSync(path.join(root, "app.js"), "utf8");
const markup = fs.readFileSync(path.join(root, "index.html"), "utf8");
class Element {
  constructor() {
    this.children = []; this.className = ""; this.textContent = "";
    this.classList = {add: name => {this.className += " " + name;}};
    this.selectors = {};
  }
  append(...children) {this.children.push(...children);}
  replaceChildren() {this.children = [];}
  querySelector(selector) {return this.selectors[selector] ??= new Element();}
}
const elements = {};
const ctx = vm.createContext({document: {
  createElement: () => new Element(),
  querySelector: selector => elements[selector] ??= new Element(),
}, Date});
vm.runInContext(source.slice(0, source.indexOf('document.querySelectorAll(".tab").forEach((button)')), ctx);
const now = Date.now();
const run = (expr) => vm.runInContext(expr, ctx);
ctx.node = {id:"ci04", label:"CI04", role:"KVM Virtualized Worker", reachable:true,
  state:"IDLE", sampled_at:new Date(now).toISOString(), logical_cpus:4,
  cores:[1,2,3,4], cpu_percent:3, memory_available_bytes:2147483648,
  memory_total_bytes:6442450944, task:null};
test("fresh and stale samples, separated from SSH duration and tasks", () => {
  ctx.now = now;
  assert.equal(run("computeNode(node, now).logical_cpus"), 4);
  assert.equal(run("computeNode(node, now+16000).state"), "STALE");
  assert.equal(run("computeNode(node, now+16000).cpu_percent"), null);
  assert.equal(run("computeNode(node, now, true).task"), null);
  assert.equal(run("computeNode({...node,reachable:false,state:'OFFLINE'},now).state"), "OFFLINE");
  assert.equal(run("computeNode({...node,sampled_at:null},now).state"), "STALE");
});
test("five cards/dispatch identities and unknown visual state", () => {
  for (const id of ["ci01","ci02","ci03","ci04"]) assert.match(markup,new RegExp('id="flow-'+id+'"'));
  ctx.payload = {nodes:["agt","ci01","ci02","ci03","ci04"].map(id=>({...ctx.node,id,label:id,reachable:id!=="ci04",state:id==="ci04"?"UNKNOWN":"IDLE"})), dispatch:null};
  run("renderNodes(payload.nodes);renderDispatch(payload)");
  assert.equal(elements["#node-grid"].children.length,5);
  assert.match(elements["#flow-ci04"].className,/unknown/);
  assert.doesNotMatch(elements["#flow-ci03"].className,/unknown|fail|running/);
  ctx.payload.computeUnavailable=true;
  run("renderDispatch(payload)");
  assert.match(elements["#dispatch-title"].textContent,/desconhecido/);
});
