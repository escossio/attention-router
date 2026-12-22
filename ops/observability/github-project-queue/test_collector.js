'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const script = new Function('value','HttpRequest',fs.readFileSync(__dirname+'/collector.js','utf8'));
const cfg = {github_token:'fixture-read',zabbix_token:'fixture-history',zabbix_url:'https://zabbix.invalid/api_jsonrpc.php',itemid:'42',owner:'fixture',number:1};
const issue = (n,status,archived=false) => ({id:'P'+n,isArchived:archived,fieldValueByName:{name:status},content:{__typename:'Issue',id:'I'+n,number:n,url:'https://github.com/example/repo/issues/'+n,state:'OPEN',repository:{nameWithOwner:'example/repo'}}});
const page=(nodes,next=null)=>({nodes,pageInfo:{hasNextPage:!!next,endCursor:next}});
const comment=(id,body,login='fixture')=>({id,body,author:{login}});
let tests=0;
function run(rows, old=null, comments=[], options={}) {
  let calls=[], snapshot;
  class HttpRequest {
    addHeader(){}
    getStatus(){return this.status;}
    post(url,body) {
      let req=JSON.parse(body); calls.push(req); this.status=200;
      if(req.method==='item.get')return JSON.stringify({result:options.noAccess?[]:[{itemid:'42'}]});
      if(req.method==='history.get')return JSON.stringify({result:old?[{value:JSON.stringify(old)}]:[]});
      if(options.githubFailure){this.status=503;return '{}';}
      assert.match(req.query,/^query\(/); assert.doesNotMatch(req.query,/mutation/);
      if(req.query.includes('projectV2')) {
        if(options.incomplete)return JSON.stringify({errors:[{message:'bad page'}],data:{}});
        const p=req.variables.cursor?page(rows.slice(1)):page(rows.slice(0,1),rows.length>1?'next':null);
        return JSON.stringify({data:{user:{projectV2:{items:p}}}});
      }
      const p=req.variables.cursor?page(comments.slice(1)):page(comments.slice(0,1),comments.length>1?'comments-next':null);
      return JSON.stringify({data:{node:{comments:p}}});
    }
  }
  snapshot=JSON.parse(script(JSON.stringify(cfg),HttpRequest));
  tests++;return {snapshot,calls};
}
let a=run([issue(1,'Fila de execução'),issue(2,'Planejado')]);
assert.equal(a.snapshot.events.length,0); assert.equal(Object.keys(a.snapshot.items).length,2);
assert.equal(a.calls.filter(c=>c.query?.includes('projectV2')).length,2);
let b=run([issue(1,'Fila de auditoria'),issue(2,'Aguardando proprietário'),issue(3,'Fila de execução')],a.snapshot);
assert.deepEqual(b.snapshot.events.map(e=>[e.issue,e.from,e.to]),[[1,'Fila de execução','Fila de auditoria'],[2,'Planejado','Aguardando proprietário'],[3,'Fora do projeto','Fila de execução']]);
assert.ok(b.snapshot.events.every(e=>e.url && e.observed_at));
assert.equal(run([issue(1,'Fila de auditoria'),issue(2,'Aguardando proprietário'),issue(3,'Fila de execução')],b.snapshot).snapshot.events.length,0);
const claims=[comment('a','## Assunção — EXECUÇÃO'),comment('b','## Assunção — EXECUÇÃO')];
let c=run([issue(1,'Em execução')],b.snapshot,claims);
assert.equal(c.snapshot.events[0].kind,'possible_claim_conflict');
assert.equal(run([issue(1,'Em execução')],c.snapshot,claims).snapshot.events.length,0);
assert.equal(run([issue(1,'Em execução')],null,claims).snapshot.events.length,0);
assert.equal(run([issue(1,'Em execução')],b.snapshot,[claims[0],comment('r','## Retorno — EXECUÇÃO'),claims[1]]).snapshot.events.length,0);
assert.equal(run([issue(1,'Em execução')],b.snapshot,[claims[0],comment('x','## Assunção — EXECUÇÃO','other')]).snapshot.events.length,0);
assert.throws(()=>run([issue(1,'Unexpected')],b.snapshot),/unknown project status/);
assert.throws(()=>run([issue(1,'Planejado')],b.snapshot,[],{githubFailure:true}),/GitHub HTTP 503/);
assert.throws(()=>run([issue(1,'Planejado')],b.snapshot,[],{incomplete:true}),/GitHub API error/);
assert.throws(()=>run([issue(1,'Planejado')],b.snapshot,[],{noAccess:true}),/snapshot item not readable/);
assert.throws(()=>run([issue(1,'Planejado'),issue(1,'Planejado')],b.snapshot),/duplicate/);
assert.equal(run([issue(1,'Planejado',true)],b.snapshot).snapshot.events.length,0);
console.log('PASS: baseline, pagination, all target transitions including newly added, unchanged dedupe, claim heuristic/reset/foreign author, partial/error/access rejection, archive:',tests,'successful collection cycles; 5 expected failures');
