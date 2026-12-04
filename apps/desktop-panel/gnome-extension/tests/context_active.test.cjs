const fs = require('fs'), vm = require('vm'), assert = require('node:assert/strict');
class Actor {
    constructor(props={}) { Object.assign(this, props); this.children=[]; this.handlers={}; this.clutter_text={}; this.visible=true; }
    add_child(c) { this.children.push(c); }
    connect(s, f) { this.handlers[s]=f; }
    hide() { this.visible=false; } show() { this.visible=true; }
    click() { if (this.reactive !== false) this.handlers.clicked?.(); }
    destroy() { this.handlers.destroy?.(); }
}
const St={BoxLayout:Actor, Button:Actor, Label:Actor};
function load(file, name) {
    const text=fs.readFileSync(`apps/desktop-panel/gnome-extension/${file}`,'utf8')
        .replace(/^import .*;\r?\n/gm,'').replace(`export function ${name}`,`function ${name}`)+`\nthis.${name} = ${name};`;
    const GLib={PRIORITY_DEFAULT:0,SOURCE_REMOVE:false,SOURCE_CONTINUE:true,timeout_add:()=>1,Source:{remove(){}}};
    const context={St,GLib,t:x=>x}; vm.runInNewContext(text,context); return context[name];
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
(async () => {
    const createActive=load('active-document.js','createActiveDocument');
    const calls=[]; let failClear=false; const runtime={async request(method,route,payload) {
        calls.push([route,payload]); if (route.endsWith('/clear') && failClear) throw Error('offline');
        return {source_id:'s', source_name:'file.txt'};
    }};
    const doc=createActive({runtime}); await doc.load(); assert.equal(doc.actor.visible,true);
    assert.equal(JSON.stringify(doc.sources()), '[{"source_id":"s"}]');
    doc.actor.children[0].click(); assert.equal(JSON.stringify(doc.sources()),'[]');
    doc.actor.children[0].click(); doc.setBusy(true); doc.actor.children[1].click(); assert.equal(calls.length,1);
    doc.setBusy(false); failClear=true; doc.actor.children[1].click(); await tick();
    assert.equal(doc.actor.visible,true); assert.equal(doc.actor.children[0].label,'Не удалось закрыть документ');
    failClear=false; doc.actor.children[1].click(); await tick(); assert.equal(doc.actor.visible,false);
    doc.activate('new','new.txt'); assert.equal(JSON.stringify(doc.sources()), '[{"source_id":"new"}]');
    doc.destroy();
    const createContext=load('context-settings.js','createContextSettings');
    let state={context_tokens:32768, estimated_input_tokens:20000,reserved_output_tokens:2000,required_tokens:22000,provider_scope:'api',busy:false};
    let failUpdate=false; const ctxRuntime={async request(method, route, payload) {
        if (route.endsWith('/update')) { if (failUpdate) throw Error('busy'); state={...state,context_tokens:payload.context_tokens}; }
        if (route.endsWith('/compress')) state={...state,busy:true,compression:{state:'running'}};
        return {...state};
    }};
    const card=createContext({runtime:ctxRuntime}); await tick();
    const [small, current, large]=card.children[3].children;
    assert.equal(small.reactive,false); assert.equal(current.reactive,false); assert.equal(large.reactive,true);
    large.click(); await tick(); assert.equal(state.context_tokens,65536);
    failUpdate=true; current.click(); await tick(); assert.match(card.children[1].text,/Не удалось изменить/);
    assert.equal(card.children[5].reactive,true);
    card.children[5].click(); await tick();
    assert.equal(card.children[5].reactive,false);
    assert.match(card.children[6].text,/Идёт сжатие/);
    state={...state,busy:true}; card.children[4].click(); await tick(); assert.equal(current.reactive,false);
    card.destroy(); console.log('active document and context settings passed');
})().catch(e=>{ console.error(e); process.exitCode=1; });
