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
  const ctx=vm.createContext({chrome:{runtime:{onInstalled:event,onStartup:event},alarms:{onAlarm:event},action:{onClicked:event}},
    importScripts:noop,URL,location:new URL(url),document:ok,getComputedStyle:()=>({})})
  vm.runInContext(src,ctx)
  const remote="https://www.avito.ru/rossiya?q=test&d=1"
  const waits=[]
  ctx.read=({url})=>new Promise(resolve=>waits.push(()=>resolve({url})))
  const pending=ctx.loadRequest({url,pairedUrl:remote,detail:false},{})
  assert.equal(waits.length,2)
  waits[1]()
  waits[0]()
  const loaded=await pending
  assert.equal(loaded.pair[0].url,url)
  assert.equal(loaded.pair[1].url,remote)
  const nav = {origin:ctx.location.origin,href:url+"&p=2&context=discard",rel:"next",
      closest:sel=>sel.includes("pagination"),getAttribute:()=>null}
  ok.querySelectorAll=sel=>sel==="a[href]"?[nav]:[]
  const result=ctx.inspectPage(false)
  assert.equal(result.nextPage,2)
  assert.equal(result.nextHref,url+"&p=2")
  assert.equal(result.pager,"link")
  ok.querySelectorAll=()=>[]
  assert.equal(ctx.inspectPage(false).pager,"no-navigation")
  const dom=fs.readFileSync(path.join(__dirname,"../scripts/avito_extension/avito_dom.js"),"utf8")
  vm.runInContext(dom,ctx)
  const el = label=>({innerText:label,getClientRects:()=>[{}],closest:()=>null,getAttribute:()=>null})
  const button=el("Купить с доставкой")
  const review=el("1 234 отзыва")
  ctx.document={title:"по низкой цене с доставкой | Авито",querySelector:()=>null,
      querySelectorAll:sel=>sel.includes("delivery")?[button]:sel.includes('a[href*="review"]')?[review]:[]}
  assert.equal(ctx.readAvito(true).reviews,"1 234")
  assert.equal(ctx.readAvito(true).delivery,true)
  button.innerText="Авито Доставка"
  assert.equal(ctx.readAvito(true).delivery,null)
  button.innerText="Доставка недоступна"
  assert.equal(ctx.readAvito(true).delivery,false)
  review.closest=()=>({})
  assert.equal(ctx.readAvito(true).reviews,null)
  console.log("Offline extension tests passed: restrictions, pagination, seller and shipping")
})().catch(e=>{console.error(e);process.exitCode=1})
