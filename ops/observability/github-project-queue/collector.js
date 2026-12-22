/* Zabbix 7.4 Script item body. No dependencies, no GitHub mutations. */
var cfg = JSON.parse(value);
var targets = ['Fila de execução', 'Fila de auditoria', 'Aguardando proprietário'];
var statuses = ['Planejado', 'Fila de execução', 'Em execução', 'Fila de auditoria', 'Aguardando proprietário', 'Concluído'];
function fail(message) { throw new Error(message); }
function post(url, token, payload, kind) {
    var http = new HttpRequest();
    http.addHeader('Content-Type: application/json');
    http.addHeader('Authorization: Bearer ' + token);
    var raw;
    try { raw = http.post(url, JSON.stringify(payload)); } catch (e) { fail(kind + ' transport failure'); }
    if (http.getStatus() !== 200) fail(kind + ' HTTP ' + http.getStatus());
    var result;
    try { result = JSON.parse(raw); } catch (e) { fail(kind + ' invalid JSON'); }
    if (!result || result.errors || result.error) fail(kind + ' API error');
    return result;
}
function graphql(query, variables) {
    var result = post('https://api.github.com/graphql', cfg.github_token, {query: query, variables: variables}, 'GitHub');
    if (!result.data) fail('GitHub missing data');
    return result.data;
}
function pages(fetchPage, consume) {
    var cursor = null, seen = {}, count = 0;
    do {
        if (++count > 100) fail('pagination limit');
        var p = fetchPage(cursor);
        if (!p || !Array.isArray(p.nodes) || !p.pageInfo || typeof p.pageInfo.hasNextPage !== 'boolean') fail('invalid page');
        p.nodes.forEach(consume);
        if (!p.pageInfo.hasNextPage) return;
        cursor = p.pageInfo.endCursor;
        if (!cursor || seen[cursor]) fail('invalid pagination cursor');
        seen[cursor] = true;
    } while (true);
}
function previous() {
    var access = post(cfg.zabbix_url, cfg.zabbix_token, {jsonrpc:'2.0',method:'item.get',params:{output:['itemid'],itemids:[cfg.itemid]},id:2}, 'Zabbix');
    if (!Array.isArray(access.result) || access.result.length !== 1 || String(access.result[0].itemid) !== String(cfg.itemid)) fail('snapshot item not readable');
    var res = post(cfg.zabbix_url, cfg.zabbix_token, {jsonrpc:'2.0', method:'history.get', params:{output:['value'], history:4, itemids:[cfg.itemid], sortfield:'clock', sortorder:'DESC', limit:1}, id:1}, 'Zabbix');
    if (!Array.isArray(res.result)) fail('Zabbix invalid history response');
    if (!res.result.length) return null;
    var old;
    try { old = JSON.parse(res.result[0].value); } catch(e) { fail('invalid previous snapshot'); }
    if (!old || old.version !== 1 || !old.items || Array.isArray(old.items) || !old.observed_at) fail('invalid previous snapshot');
    return old;
}
function conflict(issue, owner) {
    // Conservative heuristic: consecutive explicit claims by the owner with no explicit return/decision between.
    // Same GitHub account can represent multiple sessions; never assert an atomic lock violation.
    var claims = 0, ids = {};
    pages(function(cursor) {
        var d = graphql('query($id:ID!,$cursor:String){node(id:$id){... on Issue{comments(first:100,after:$cursor){nodes{id body author{login}} pageInfo{hasNextPage endCursor}}}}}', {id:issue.id,cursor:cursor});
        return d.node && d.node.comments;
    }, function(c) {
        if (!c || !c.id || ids[c.id]) fail('invalid or duplicate comment');
        ids[c.id] = true;
        if (!c.author || c.author.login !== owner || typeof c.body !== 'string') return;
        var heading = c.body.trim().split('\n')[0].replace(/^[#*\s]+|[*\s]+$/g,'').toLowerCase();
        if (/^(retorno|devolutiva|parecer|decisão|auditoria|correção|encerramento)\b/.test(heading)) claims = 0;
        else if (/^assunção\b/.test(heading) || /^execução.{0,12}em execução\b/.test(heading)) claims++;
    });
    return claims > 1;
}
function collect() {
    if (!cfg.github_token || !cfg.zabbix_token || !cfg.itemid || !cfg.owner || !cfg.number || !cfg.zabbix_url) fail('missing configuration');
    var old = previous(), items = {}, nodeIds = {};
    pages(function(cursor) {
        var d = graphql('query($owner:String!,$number:Int!,$cursor:String){user(login:$owner){projectV2(number:$number){items(first:100,after:$cursor){nodes{id isArchived fieldValueByName(name:"Status"){... on ProjectV2ItemFieldSingleSelectValue{name}} content{__typename ... on Issue{id number url state repository{nameWithOwner}}}} pageInfo{hasNextPage endCursor}}}}}', {owner:cfg.owner,number:Number(cfg.number),cursor:cursor});
        return d.user && d.user.projectV2 && d.user.projectV2.items;
    }, function(n) {
        if (!n || !n.id || nodeIds[n.id]) fail('invalid or duplicate project item');
        nodeIds[n.id] = true;
        if (n.isArchived) return;
        if (!n.content) fail('inaccessible project item');
        if (n.content.__typename !== 'Issue') return;
        var i = n.content;
        if (!i.id || !i.url || !i.number || !i.repository) fail('invalid issue');
        var s = n.fieldValueByName && n.fieldValueByName.name;
        if (statuses.indexOf(s) < 0) fail('unknown project status');
        if (items[i.id]) fail('duplicate issue');
        items[i.id] = {number:i.number,url:i.url,status:s,conflict:i.state === 'OPEN' && s === 'Em execução' ? conflict(i,cfg.owner) : false};
    });
    var ts = new Date().toISOString(), events = [];
    if (old) Object.keys(items).sort().forEach(function(id) {
        var curr=items[id], prev=old.items[id], before=prev ? prev.status : 'Fora do projeto';
        if (before !== curr.status && targets.indexOf(curr.status) >= 0) events.push({kind:'transition',issue:curr.number,from:before,to:curr.status,observed_at:ts,url:curr.url});
        if (curr.conflict && (!prev || !prev.conflict)) events.push({kind:'possible_claim_conflict',issue:curr.number,from:before,to:curr.status,observed_at:ts,url:curr.url});
    });
    var snapshot = JSON.stringify({version:1,observed_at:ts,items:items,events:events});
    // Zabbix text history has a 64 KiB limit; fail before any silent truncation.
    if (encodeURIComponent(snapshot).replace(/%[0-9A-F]{2}/g,'x').length > 60000) fail('snapshot exceeds safe history size');
    return snapshot;
}
return collect();
