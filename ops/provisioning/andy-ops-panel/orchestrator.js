/* Dashboard composition adapted from OpenAI Symphony DashboardLive, Apache-2.0.
 * See SYMPHONY-LICENSE and SYMPHONY-NOTICE. No controller actions. */
(() => {
  "use strict";
  const root = document.getElementById("orchestrator-content");
  const tab = document.querySelector('[data-tab="orchestrator"]');
  const unknown = "Desconhecido";
  const text = (v) => v == null ? unknown : String(v);
  function node(tag, value, cls) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (value != null) n.textContent = value;
    return n;
  }
  function issue(n) {
    if (!Number.isSafeInteger(n) || n <= 0) return node("span", unknown);
    const a = node("a", "#" + n);
    a.href = "https://github.com/escossio/attention-router/issues/" + n;
    a.target = "_blank"; a.rel = "noopener noreferrer";
    return a;
  }
  function card(parent, label, value, detail) {
    const box = node("article", null, "orc-metric-card");
    box.append(node("p", label, "orc-metric-label"), node("p", text(value), "orc-metric-value"), node("p", detail, "orc-metric-detail"));
    parent.append(box);
  }
  function section(title) {
    const box = node("section", null, "orc-section-card");
    box.append(node("h3", title)); root.append(box); return box;
  }
  function table(parent, headers, rows) {
    const wrap = node("div", null, "orc-table-wrap");
    const t = node("table"); const head = node("thead"); const h = node("tr");
    headers.forEach(x => h.append(node("th", x)));
    head.append(h); t.append(head);
    const body = node("tbody");
    rows.forEach(row => {
      const tr = node("tr");
      row.forEach(x => { const td = node("td"); if (x instanceof Node) td.append(x); else td.textContent = text(x); tr.append(td); });
      body.append(tr);
    });
    t.append(body); wrap.append(t); parent.append(wrap);
  }
  function usage(t) {
    if (!t) return unknown;
    return ["Entrada: " + text(t.input_tokens), "Saída: " + text(t.output_tokens),
      "Cache (subconjunto da entrada): " + text(t.cached_input_tokens),
      "Raciocínio (subconjunto da saída): " + text(t.reasoning_output_tokens)].join(" · ");
  }
  const statuses = {disabled:"Fonte não configurada", unavailable:"Snapshot indisponível",
    access_denied:"Acesso à fonte negado", invalid:"Snapshot inválido", stale:"Dados expirados",
    timeout:"Tempo limite da consulta", auth:"Autenticação MGMT necessária", error:"Falha na consulta"};
  // Progress and witnessed phase have their own evidence lifetime, not the heartbeat's.
  function recentProgressAge(row, observedAt, now) {
    if (row.progress_age_seconds == null) return null;
    const age = row.progress_age_seconds + Math.max(0,(now-Date.parse(observedAt))/1000);
    return Number.isFinite(age) && age <= 30 ? Math.floor(age) : null;
  }
  let current = null;
  function render(d) {
    current = d;
    root.replaceChildren();
    const hero = node("header", null, "orc-section-card");
    hero.append(node("h2", "Orquestrador — observabilidade"), node("p", "Projeção v1 · somente leitura · auditoria manual"));
    root.append(hero);
    const fresh = d.status === "fresh" && Date.parse(d.valid_until) >= Date.now();
    if (!fresh) {
      hero.append(node("p", statuses[d.status === "fresh" ? "stale" : d.status] || statuses.error, "orc-alert"));
      if (d.observed_at) hero.append(node("p", "Última observação: " + d.observed_at));
      return;
    }
    const age = Math.max(0, Math.floor((Date.now() - Date.parse(d.observed_at))/1000));
    hero.append(node("p", "Observado há " + age + " s · " + d.observed_at + " · válido até " + d.valid_until));
    const metrics = node("div", null, "orc-metric-grid"); root.append(metrics);
    const queueOnly = d.observation_scope === "queue_only";
    if (queueOnly) hero.append(node("p", "Coleta pontual da fila GitHub; runtime e recibos não observados."));
    const modes = {inactive:"Desabilitado", dry_run:"Dry-run", isolated_pilot:"Piloto isolado"};
    const health = {idle:"Ocioso", running:"Executando", blocked:"Bloqueado", unknown};
    card(metrics,"Modo",modes[d.mode] || unknown,"Modo declarado pelo produtor");
    card(metrics,"Saúde",health[d.health] || unknown,"Última coleta GitHub: " + text(d.last_poll?.outcome));
    card(metrics,"Slots",queueOnly ? unknown : d.running_count + " / " + d.slot_limit,queueOnly ? "Capacidade prevista: " + d.slot_limit + "; ocupação não observada" : "Runtime observado, não estado do Project");
    card(metrics,"Reconciliação",d.pending_reconciliation_count,"Pendências fora da execução ativa");
    const q = section("GitHub Projects — estado da fila");
    if (d.queue) {
      table(q,["Estado","Chamados"],Object.entries(d.queue.counts));
      const pilots = d.queue.pilots;
      q.append(node("h4","Pilotos allowlisted (estado observado; não é prova de autorização vigente)"));
      if (pilots.length) table(q,["Chamado","Estado"],pilots.map(p => [issue(p.issue),p.state]));
      else q.append(node("p","Nenhum piloto allowlisted observado."));
    } else q.append(node("p","Fila desconhecida; coleta falhou ou ainda não ocorreu."));
    const active = section("Sessão ativa — runtime");
    if (d.running) {
      const duration = d.running.started_at ? Math.max(0, Math.floor((Date.parse(d.observed_at)-Date.parse(d.running.started_at))/1000)) + " s" : unknown;
      table(active,["Chamado","Início","Duração na observação","Tokens"],[[issue(d.running.issue),d.running.started_at,duration,usage(d.running.tokens)]]);
    } else active.append(node("p",queueOnly ? "Sessões não observadas nesta coleta." : "Nenhuma sessão ativa observada."));
    const states = {active:"Heartbeat verificado",waiting:"Espera legítima",
      unknown:"Atividade desconhecida",suspect_inactive:"Inatividade suspeita",
      terminated_without_return:"Término sem devolutiva",orphan:"Órfão"};
    const reasons = {evidence_unavailable:"Evidência indisponível",host_or_boot_changed:"Host/boot mudou",
      sample_expired:"Amostra expirada",identity_mismatch:"Identidade divergente",
      absence_confirmed:"Ausência confirmada",return_recorded:"Recibo registrado",
      live_without_expected_owner:"Sem controlador/estado esperado",heartbeat_unavailable:"Heartbeat indisponível",
      heartbeat_expired:"Heartbeat vencido",waiting_ci:"Aguardando CI",
      waiting_dependency:"Aguardando dependência",verified_checkpoint:"Checkpoint verificado",unbound_remote:"Fila observada, agente não correlacionado"};
    const execution = section("Saúde por tentativa — somente observação");
    if (Array.isArray(d.execution_health) && d.execution_health.length)
      table(execution,["Chamado","Tentativa","Saúde","Evidência","Idade heartbeat (s)","Progresso recente","Fase testemunhada"],
        d.execution_health.map(x => {
          const expired = x.state !== "unknown" && Date.parse(x.valid_until) <= Date.now();
          const progressAge = recentProgressAge(x,d.observed_at,Date.now());
          const progress = progressAge == null ? unknown :
            ({codex_event:"Evento Codex",workspace_checkpoint:"Checkpoint workspace",terminal:"Terminal"}[x.progress_source] || unknown) + " · " + progressAge + " s";
          return [issue(x.issue),x.attempt,expired ? states.unknown : states[x.state] || unknown,
            expired ? reasons.sample_expired : reasons[x.reason] || unknown,
            expired ? null : x.heartbeat_age_seconds,progress,progressAge != null ? ({thread_open:"Sessão iniciada",turn_open:"Turno iniciado",turn_closed:"Turno encerrado"}[x.agent_phase] || unknown) : unknown];
        }));
    else execution.append(node("p","Heartbeat individual: desconhecido; nenhuma evidência por tentativa disponível."));
    execution.append(node("p","Heartbeat não prova progresso, conclusão nem autorização de reexecução."));
    if (d.manual_presence) {
      const manual = section("Atividade manual — evidência GitHub");
      const m = d.manual_presence;
      const why = {unbound:"Sem vínculo",incomplete:"Coleta incompleta",invalid_event:"Evento inválido/editado",
        conflict:"Vínculo em conflito",expired:"Checkpoint expirado",checkpoint:"Checkpoint GitHub"};
      const phases = {progress:"Progresso declarado",waiting_ci:"Espera por CI declarada",waiting_dependency:"Espera por dependência declarada"};
      const ci = {pending:"CI pendente/em curso",completed:"Checks observados encerrados (não certificação)",unknown};
      if (m.status !== "ok") manual.append(node("p",m.status === "overflow" ? "Limite de coleta excedido; atividade não confirmada." : "Fonte manual indisponível."));
      if (m.rows.length) table(manual,["Chamado","Estado administrativo","Tentativa","Atividade observada","Fase / dependência","Último checkpoint","Saúde do chat","CI"],m.rows.map(r => {
        const fresh = r.activity === "recent" && Date.parse(r.valid_until) > Date.now();
        const ciFresh = Date.parse(r.ci_valid_until) > Date.now();
        const age = r.checkpoint_at ? Math.max(0,Math.floor((Date.now()-Date.parse(r.checkpoint_at))/1000)) : null;
        const checkpoint = r.checkpoint_at ? r.checkpoint_at + " · " + age + " s · #" + r.comment_id : unknown;
        const dep = r.dependency ? " · #" + r.dependency + " (" + (r.dependency_state || "estado não confirmado") + ")" : "";
        return [issue(r.issue),"Em execução",r.attempt,fresh ? "Evidência recente" : "Não confirmado · " + (why[r.reason] || unknown),
          r.phase ? (fresh ? "" : "Histórico: ") + (phases[r.phase] || unknown) + dep : unknown,
          (fresh ? "" : "Histórico: ") + checkpoint,unknown,ciFresh ? ci[r.ci] || unknown : unknown];
      }));
      else manual.append(node("p",m.status === "ok" ? "Nenhum chamado em execução observado." : "Inventário indisponível."));
      manual.append(node("p","Checkpoint não é heartbeat, prova de identidade ou autorização de intervenção. CI separado da saúde do chat."));
    }
    const events = section("Coleta, bloqueios e últimas devolutivas");
    events.append(node("p","Última coleta: " + text(d.last_poll?.at) + " · " + text(d.last_poll?.outcome)));
    events.append(node("p","Motivo detalhado de espera/bloqueio: desconhecido (não publicado pelo produtor)."));
    if (d.last_return) table(events,["Chamado","Resultado","Horário","Duração (s)","Tokens"],[[issue(d.last_return.issue),d.last_return.outcome,d.last_return.at,d.last_return.duration_seconds,usage(d.last_return.tokens)]]);
    else events.append(node("p",queueOnly ? "Recibos não observados nesta coleta." : "Nenhuma devolutiva observada."));
    if (d.historical_return) {
      const h = d.historical_return;
      events.append(node("h4","Recibo histórico — não é execução atual"), node("p","Snapshot de origem: " + h.source_observed_at));
      table(events,["Chamado","Resultado","Horário original","Duração (s)","Tokens"],[[issue(h.issue),h.outcome,h.at,h.duration_seconds,usage(h.tokens)]]);
    }
    const totals = section("Uso de tokens");
    if (d.budget) {
      const b = d.budget;
      card(totals,"Tokens medidos",b.measured_tokens,"Entrada + saída conhecidas; inclui tentativas parciais");
      card(totals,"Tokens reservados",b.reserved_tokens,"Orçamento local, não saldo da assinatura");
      card(totals,"Reservas ativas",b.active_reservations,"Tentativas incertas: " + text(b.uncertain_attempts));
      if (b.quota.status === "known" && b.quota.valid_until * 1000 > Date.now()) {
        table(totals,["Janela","Percentual usado","Reset"],b.quota.windows.map(w => [w.kind,w.used_percent+"%",new Date(w.reset_at*1000).toISOString()]));
        totals.append(node("p", b.quota.ordinary_allowed ? "Uso ordinário permitido na observação." : "Uso ordinário não confirmado."));
      } else totals.append(node("p","Cota da conta desconhecida ou vencida."));
      totals.append(node("p","Percentuais não equivalem a tokens nem garantem capacidade futura."));
    } else {
    totals.append(node("p","Agregado histórico, custo, saldo e limite de assinatura: desconhecidos. O contrato não publica totais; cache e raciocínio não são somados novamente."));
    }
  }
  let inFlight = false, generation = 0;
  async function poll() {
    if (!tab.classList.contains("is-active") || inFlight) return;
    inFlight = true;
    const request = ++generation;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 4000);
    try {
      const r = await fetch("/api/orchestrator/state",{cache:"no-store",signal:controller.signal,credentials:"same-origin"});
      const d = r.status === 401 || r.status === 403 ? {status:"auth"} : r.ok ? await r.json() : {status:"error"};
      if (request === generation) render(d);
    } catch (err) {
      if (request === generation) render({status:err.name === "AbortError" ? "timeout" : "error"});
    } finally { clearTimeout(timeout); inFlight = false; }
  }
  tab.addEventListener("click",poll);
  window.setInterval(poll,5000);
  window.setInterval(() => {
    const now = Date.now();
    if (current?.status !== "fresh") return;
    if (Date.parse(current.valid_until) < now) {
      render({status:"stale",observed_at:current.observed_at});
      return;
    }
    let changed = false;
    const rows = current.execution_health?.map(x => {
      let row = x;
      if (x.state !== "unknown" && Date.parse(x.valid_until) <= now)
        row = {...row,state:"unknown",reason:"sample_expired",heartbeat_age_seconds:null};
      if (x.progress_age_seconds != null && recentProgressAge(x,current.observed_at,now) == null)
        row = {...row,progress_source:"none",progress_age_seconds:null,agent_phase:"unknown"};
      if (row !== x) changed = true;
      return row;
    });
    let budget = current.budget;
    if (budget?.quota.status === "known" && budget.quota.valid_until * 1000 <= now) {
      budget = {...budget,quota:{status:"unknown",source:budget.quota.source,windows:[]}};
      changed = true;
    }
    let manual = current.manual_presence;
    if (manual?.rows.some(r => (r.activity === "recent" && Date.parse(r.valid_until) <= now) ||
                                (r.ci !== "unknown" && Date.parse(r.ci_valid_until) <= now))) {
      manual = {...manual,rows:manual.rows.map(r => ({
        ...r,...(r.activity === "recent" && Date.parse(r.valid_until) <= now ? {activity:"unknown",reason:"expired"} : {}),
        ...(r.ci !== "unknown" && Date.parse(r.ci_valid_until) <= now ? {ci:"unknown",ci_valid_until:null} : {})
      }))};
      changed = true;
    }
    if (changed) render({...current,execution_health:rows,budget,...(manual ? {manual_presence:manual} : {})});
  },1000);
})();
