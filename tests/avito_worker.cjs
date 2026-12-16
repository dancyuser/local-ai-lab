// Offline model of browser callbacks. No network, no extension installation.
const fs = require("node:fs")
const vm = require("node:vm")
const assert = require("node:assert/strict")
const path = require("node:path")
const src = fs.readFileSync(path.join(__dirname,"../scripts/avito_extension/worker.js"),"utf8")
const noop = () => {}
const event = {addListener:noop}
const url = "https://www.avito.ru/sankt-peterburg?q=test"
function makePage(text="", button=false, cards=false) {
  return {
    title:"Авито", body:{innerText:text},
    querySelector:sel=>cards && !sel.includes("pagination") ? {} : null,
    querySelectorAll:sel=>button && sel.startsWith("button") ? [{
      innerText:"Пройти проверку", getAttribute:()=>null, getBoundingClientRect:()=>({width:30,height:10})
    }] : []
  }
}
async function test(pages, expected) {
  const notices = []
  let removed = 0
  const chrome = {
    tabs:{create:async()=>({id:1}),get:async()=>({id:1,url,status:"complete",active:false}),
          remove:async()=>{removed++}},
    scripting:{executeScript:async ({func,args})=>{
      if(func.name==="inspectPage") {
        assert(pages.length)
        ctx.document=pages.shift()
      }
      return [{result:func(...args)}]
    }},
    runtime:{onInstalled:event,onStartup:event}, alarms:{onAlarm:event},
    action:{onClicked:event,setTitle:noop,setBadgeText:noop}
  }
  const ctx = vm.createContext({chrome,URL,location:{href:url},getComputedStyle:()=>({}),
      importScripts:noop,setTimeout:cb=>cb(),readAvito:()=>["listing"]})
  vm.runInContext(src,ctx)
  const result = await ctx.read({url,detail:false},{postMessage:m=>notices.push(m)})
  assert.equal(removed,expected.removed)
  assert.equal(notices.length,expected.alerts)
  assert.equal(!!result.blocked,expected.blocked)
  assert.equal(pages.length,0)
}
;(async()=>{
  const restriction = "Страница не загрузилась из-за проблем с IP"
  const plain = makePage(restriction)
  const challenge = makePage(restriction,true)
  const ok = makePage("Видеокарта RTX 3060",false,true)
  await test([plain,plain,plain],{removed:1,alerts:0,blocked:true})
  await test([challenge,challenge,ok],{removed:0,alerts:1,blocked:false})
  await test([makePage("Пройти проверку продавца",false,true)],{removed:1,alerts:0,blocked:false})
  await test([plain,challenge,ok],{removed:0,alerts:1,blocked:false})
  await test([challenge,plain,plain,plain],{removed:0,alerts:1,blocked:true})
  console.log("5 offline extension scenarios passed")
})().catch(e=>{console.error(e);process.exitCode=1})
