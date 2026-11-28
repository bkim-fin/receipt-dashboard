'use strict';
const assert=require('node:assert/strict');const {actionModel}=require('../dashboard/action-center.js');
function fixture(){return {counts:{total:2,photos:2,unavailable:0,date_unknown:0,month_mismatch:0},progress:{total:2,reviewed:2},cards:[{label:'KB',count:1}],photo_check:{state:'confirmed'},automatic:{data:{stale:false,counts:{complete:2,missing:0,review:0}}},closeout:{sent:true,final:true,package:true,cleanup:'complete',stale:false},delivery:{dext_complete:true}};}
let d=fixture();assert.equal(actionModel(d).tasks.length,0);assert.equal(actionModel(d).stages.length,4);
d=fixture();d.automatic.data.stale=true;assert.equal(actionModel(d).automatic,null);assert(actionModel(d).waiting.some(x=>x.stage===2));
d=fixture();d.cards[0].count=null;assert(actionModel(d).tasks.some(x=>x.stage===1));
d=fixture();d.closeout={};assert(actionModel(d).tasks.some(x=>x.stage===3));assert(actionModel(d).waiting.some(x=>x.stage===4));
d=fixture();d.closeout.stale=true;assert(actionModel(d).tasks.some(x=>x.stage===4));
d=fixture();d.automatic.data.counts.review=1;assert(actionModel(d).tasks.some(x=>x.stage===2));
console.log('PASS four decision stages, unknown/stale data, missing cards, dependencies, changed handoff');
