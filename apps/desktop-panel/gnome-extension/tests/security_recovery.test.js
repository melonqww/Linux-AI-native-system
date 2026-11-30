import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {t} from '../i18n.js';
import {securityPresentation,securityScanPresentation,securityJobPresentation} from '../panel-presenter.js';
const source=readFileSync(new URL('../extension.js',import.meta.url),'utf8');
const start=source.indexOf('    _stopSecurityJobTracking() {');
const end=source.indexOf('\n    _renderSecurityJob(',start);
assert.ok(start>=0&&end>start);
const methodsSource=source.slice(start,end).replace("\n    async _pollSecurityJob", ",\n    async _pollSecurityJob");
const removed=[];
const methods=new Function('t','GLib','securityJobPresentation','notifyUser','SECURITY_SCAN_TITLES',`return ({${methodsSource}});`)(
    t, {Source:{remove(id){removed.push(id);}}}, job=>({final:['completed','failed','partial','cancelled'].includes(job.state),title:job.state,detail:'result'}),()=>{},{},
);
function view(status){
    return {...methods,_runtime:{securityJobStatus:status},_securityJobId:'old',_securityJobPollSourceId:7,_securityScanInFlight:true,
        _securityCancelButton:{hide(){this.hidden=true;}},_setSecurityScanBusy(value){this.busy=value;},
        _securityScanResult:{set_text(text){this.text=text;}},_renderSecurityJob(job){this.rendered=job;},async _refreshSecurity(){this.refreshed=true;}};
}
test('missing job after restart releases controls after successful rediscovery',async()=>{
    const v=view(async id=>{if(id)throw new Error('gone');return {job:null};});
    await v._pollSecurityJob();
    assert.equal(v._securityJobId,null);assert.equal(v.busy,false);
    assert.equal(v._securityScanInFlight,false);assert.equal(v._securityCancelButton.hidden,true);
    assert.equal(v.refreshed,true);assert.ok(removed.includes(7));
});
test('unreachable backend remains reserved and recovers to a new active job',async()=>{
    let offline=true;
    const v=view(async id=>{if(offline||id)throw new Error('offline');return {job_id:'new',state:'running'};});
    await v._pollSecurityJob();assert.equal(v._securityJobId,'old');assert.equal(v._securityScanInFlight,true);
    assert.match(v._securityScanResult.text,/Нет связи/);
    offline=false;await v._pollSecurityJob();assert.equal(v._securityJobId,'new');assert.equal(v.rendered.state,'running');
});
test('terminal job removes the existing timer and restores controls',async()=>{
    const v=view(async()=>({job_id:'old',state:'completed',target:'file'}));
    await v._pollSecurityJob();assert.equal(v._securityJobPollSourceId,0);assert.equal(v.busy,false);
});
test('scanner configuration never implies checked engine or current signatures',()=>{
    const result=securityPresentation({module:{state:'ready'},posture:{verdict:'no_findings',observations:[{check_id:'scanner_rules',state:'healthy',reason_code:'clamd_and_local_rules'}]}});
    assert.notEqual(result.summary.label,'Защита активна');
    assert.equal(result.checks[0].status,'Правила подключены');
    assert.match(result.checks[0].detail,/не проверяются/);
});
test('interrupted quarantine records require manual review without restore action',()=>{
    const result=securityPresentation({module:{state:'ready'},quarantine:{recovery_items:[{quarantine_id:'id',relative_path:'file.bin',state:'restoring',error_code:'restore_interrupted'}],items:[]}});
    assert.equal(result.quarantine.length,1);assert.equal(result.quarantine[0].canRestore,false);
    assert.match(result.quarantine[0].title,/ручная проверка/);
    const start=source.indexOf('    _securityQuarantineItem(item) {');
    const end=source.indexOf('\n    async _prepareSecurityQuarantine(',start);
    let buttons=0;
    const row={add_child(){}};
    const method=new Function('t','St',`return ({${source.slice(start,end)}});`)(t,{Button:class{constructor(){buttons++;}}})._securityQuarantineItem;
    assert.equal(method.call({_securityItem:()=>row},result.quarantine[0]),row);assert.equal(buttons,0);
});
test('detection does not hide incomplete coverage',()=>{
    const result=securityScanPresentation({status:'partial',verdict:'malware_detected',scanned_files:1,threat_files:1,unknown_files:2});
    assert.equal(result.title,'Обнаружены угрозы');assert.match(result.detail,/неполная/);
});

test('cancelled and failed checks keep already detected threats visible',()=>{
    for (const state of ['cancelled','failed']) {
        const result=securityJobPresentation({state,threat_files:1,scanned_files:2});
        assert.equal(result.style,'error');assert.match(result.detail,/угроз: 1/);
    }
});
