// Execute the installed renderer against a moving Settings row, without an editor or network.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const code = fs.readFileSync(process.argv[2],"utf8");
const plain = fs.readFileSync(process.argv[3],"utf8").split("/* ORION_ULTRA_BANNER_START */")[1].split("/* ORION_ULTRA_BANNER_END */")[0];
const row = {top:1024, width:258};
const timers = [];
const events = {};
class Node {
  constructor(tag) {
    this.tag = tag;
    this.dataset = {}; this.style = {}; this.children = [];
    this.textContent = "";
  }
  append(...items) { for(const it of items) {it.parentElement=this;this.children.push(it);} }
  appendChild(child) {this.append(child);}
  addEventListener(name,fn) {this[name]=fn;}
  replaceChildren(...items) {this.children=[];this.append(...items);}
  remove() { this.parentElement.children=this.parentElement.children.filter(x=>x!==this); }
  closest() {return this;}
  getAttribute() {return "";}
  set innerHTML(_) {throw Error("unexpected dynamic HTML in profile");}
}
const body = new Node("body"), head = new Node("head"), sidebar=new Node("aside"), btn=new Node("button");
body.append(sidebar);sidebar.append(btn);btn.textContent="Settings";
btn.getBoundingClientRect=()=>({top:row.top,height:40,width:180,left:15});
sidebar.getBoundingClientRect=()=>({left:0,width:row.width,height:1000,top:80});
const document={head,body,createElement:tag=>new Node(tag),querySelectorAll:()=>[btn],
  getElementById:id=>body.children.concat(head.children).find(x=>x.id===id)};
const window={addEventListener:(event,fn)=>events[event]=fn,dispatchEvent:e=>events[e.type]?.()};
const context=vm.createContext({window,document,innerHeight:1080,Event,Symbol,AbortController,
  requestAnimationFrame:fn=>fn(), setTimeout:()=>1, clearTimeout:()=>{}, setInterval:fn=>timers.push(fn),
  fetch:async()=>{throw Error("offline")}});
const current=()=>document.getElementById("orion-claude-ultra-banner");
(async()=>{
  assert(!code.includes("/* PROFILE_SEED */ null"));
  vm.runInContext(plain,context);
  vm.runInContext(code,context);
  vm.runInContext(code,context);
  assert.equal(timers.length,1);
  await timers[0]();
  assert.equal(current().style.width,"238px");
  assert.equal(current().style.bottom,"64px");
  assert.equal(current().children[0].children[0].tag,"img");
  assert(current().children[1].children[0].children[0].textContent.length>0);
  row.width=60;events.resize();assert.equal(current().style.display,"none");
  row.width=284; row.top=1000;events.resize();
  assert.equal(current().style.display,"flex");assert.equal(current().style.bottom,"88px");
  current().remove();await timers[0]();assert(current());
  context.fetch=async()=>({ok:true,json:async()=>({enabled:false})});
  await timers[0]();assert(!current());
  console.log("Banner offline, resize, reattachment, single owner and removal passed");
})().catch(err=>{console.error(err.message);process.exitCode=1;});
