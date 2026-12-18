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
  const flashes=[],selected=[]
  const chrome = {
    windows:{update:async(id,opts)=>{assert.equal(id,7);flashes.push(opts.drawAttention)},create:async()=>({id:7,tabs:[{id:9}]})},
    tabs:{create:async args=>{assert.equal(args.windowId,7);return {id:1,windowId:7}},update:async(id,opts)=>{assert.equal(id,1);selected.push(opts.active && opts.highlighted)},get:async()=>({id:1,url,status:"complete",active:false}),
          remove:async()=>{removed++}},
    scripting:{executeScript:async ({func,args})=>{
      if(func.name==="inspectPage") {
        assert(pages.length)
        ctx.document=pages.shift()
      }
      return [{result:func(...args)}]
    }},
    runtime:{getURL:file=>"chrome-extension://test/"+file,onInstalled:event,onStartup:event}, alarms:{onAlarm:event},
    action:{onClicked:event,setTitle:noop,setBadgeText:noop}
  }
  const ctx = vm.createContext({chrome,URL,location:{href:url},getComputedStyle:()=>({}),
      importScripts:noop,clearTimeout:noop,setTimeout:(cb,ms)=>ms===60000?1:cb(),readAvito:()=>["listing"]})
  vm.runInContext(src,ctx)
  const result = await ctx.read({url,detail:false},{postMessage:m=>notices.push(m)})
  assert.deepEqual(flashes,expected.alerts?[true,false]:[])
  assert.deepEqual(selected,expected.alerts?[true]:[])
  assert.equal(removed,expected.removed)
  assert.equal(notices.length,expected.alerts)
  assert.equal(!!result.blocked,expected.blocked)
  assert.equal(pages.length,0)
}
;(async()=>{
  let alarm,starts=0
  const wake=vm.createContext({URL,chrome:{runtime:{onInstalled:event,onStartup:event},
    alarms:{onAlarm:{addListener:f=>alarm=f}},action:{onClicked:event}},importScripts:noop})
  vm.runInContext(src,wake)
  const board={path:"/rossiya/materinskie_platy",controls:{},missing:["f"]}
  const expected=new URL("https://www.avito.ru/rossiya/materinskie_platy?f=expected")
  assert.equal(wake.boardWithoutRating(expected,expected.href,board),true)
  assert.equal(wake.boardWithoutRating(expected,expected.href+"&f=duplicate",board),false)
  assert.equal(wake.boardWithoutRating(expected,expected.origin,board),false)
  assert.equal(wake.boardWithoutRating(expected,expected.href,{...board,controls:{f:false}}),false)
  assert.equal(wake.boardWithoutRating(expected,expected.href,{...board,missing:["p","f"]}),false)
  wake.start=()=>starts++
  alarm({name:"resume-check",scheduledTime:Date.now()})
  assert.equal(starts,0)
  alarm({name:"resume-check",scheduledTime:Date.now()-120000})
  assert.equal(starts,1)
  // A native exit and a failed completion each schedule exactly one restart.
  for(const failed of [false,true]) {
    let disconnected,received
    const alarms=[]
    const port={onDisconnect:{addListener:f=>disconnected=f},onMessage:{addListener:f=>received=f},
                disconnect:()=>disconnected()}
    const recovery=vm.createContext({importScripts:noop,chrome:{
      runtime:{onInstalled:event,onStartup:event,connectNative:()=>port},
      action:{onClicked:event,setTitle:noop,setBadgeText:noop},
      alarms:{onAlarm:event,create:(key,opts)=>alarms.push([key,opts.delayInMinutes])}}})
    vm.runInContext(src,recovery)
    recovery.start()
    if(failed)await received({done:true,status:"failed",run:1})
    else disconnected()
    assert.deepEqual(alarms,[["native-retry",5]])
  }
  const messages=[]
  let release
  wake.read=({url})=>url==="slow"?new Promise(resolve=>release=resolve):Promise.resolve({data:{description:"ready"}})
  const batch=wake.loadRequest({url:"slow",pairedUrl:"fast",detail:true,streamDetails:true},
      {postMessage:msg=>messages.push(msg)})
  await new Promise(resolve=>setImmediate(resolve))
  assert.equal(messages.length,1)
  assert.equal(messages[0].part,1)
  release({blocked:true})
  assert.equal((await batch).pair[0].blocked,true)
  assert.equal(messages.length,1)
  const launched=[]
  let clock=0, finishFirst
  wake.Date={now:()=>clock}
  wake.setTimeout=(f,ms)=>{clock+=ms;setImmediate(f)}
  wake.read=({url})=>{
    launched.push(url)
    if(url==="first")return new Promise(resolve=>finishFirst=resolve)
    return Promise.resolve({data:{description:url}})
  }
  const roll=wake.loadRequest({url:"first",pairedUrl:"second",extraUrls:["third","fourth"],
    detail:true,streamDetails:true,rolling:true,period:15000},{postMessage:noop})
  for(let i=0;i<6;i++)await new Promise(resolve=>setImmediate(resolve))
  assert.deepEqual(launched,["first","second","third","fourth"])
  finishFirst({data:{description:"slow"}})
  assert.equal((await roll).pair.length,4)
  const filterCode=fs.readFileSync(path.join(__dirname,"../scripts/avito_extension/avito_filters.js"),"utf8")
  const request="https://www.avito.ru/rossiya/test?q=xeon&pmax=150000&f=rating&d=1&s=104"
  class FilterField {
    constructor(name,value,label="") {
      this.name=name;this.value=value;this.innerText=label;this.type=label?"checkbox":"text"
      this.checked=false
    }
    set value(v) {this.v=v}
    get value() {return this.v}
    getClientRects(){return [{}]}
    getAttribute(){return ""}
    hasAttribute(){return false}
    closest(){return null}
    click(){this.checked=!this.checked}
    dispatchEvent(){}
    blur(){}
  }
  const price=new FilterField("price-to/input","200000"),rating=new FilterField("","","Рейтинг от ★ 4,7")
  const ship=new FilterField("","","С Авито Доставкой")
  const filters=vm.createContext({URL,location:new URL("https://www.avito.ru/all/test?q=xeon&s=104"),
    HTMLInputElement:FilterField,Event,document:{querySelectorAll:()=>[price,rating,ship]}})
  vm.runInContext(filterCode,filters)
  assert.equal(filters.avitoFilters(request).missing.length,3)
  assert.equal(filters.avitoFilters(request,true).edited,true)
  assert.equal(price.value,"150000")
  assert.ok(ship.checked && rating.checked)
  assert.equal(filters.avitoFilters(request).missing.length,0)
  assert.equal(filters.avitoFilters(request,true).edited,undefined)
  filters.location=new URL(request)
  rating.checked=false
  assert.ok(filters.avitoFilters(request).missing.includes("f"))
  filters.location=new URL(request.replace("xeon","ryzen"))
  assert.ok(filters.avitoFilters(request,true).missing.includes("q"))
  assert.equal(rating.checked,false)
  filters.location=new URL(request.replace("/rossiya/test","/all/test-ASgABC/category-xeon"))
  rating.checked=true
  assert.equal(filters.avitoFilters(request).missing.length,0)
  filters.location=new URL(request.replace("/rossiya/test","/all/another/category-xeon"))
  assert.ok(filters.avitoFilters(request).missing.includes("route"))
  filters.location=new URL(request)
  filters.document.querySelectorAll=()=>[price,ship]
  assert.ok(filters.avitoFilters(request).missing.includes("f"))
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
  ctx.chrome.scripting={executeScript:()=>new Promise(()=>{})}
  ctx.setTimeout=(fn,ms)=>{assert.equal(ms,60000);fn();return 42}
  ctx.clearTimeout=id=>assert.equal(id,42)
  await assert.rejects(ctx.runScript({}),/Нет ответа вкладки/)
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
  const cards=ctx.loadRequest({url,pairedUrl:remote,detail:true},{})
  assert.equal(waits.length,4)
  waits[3]()
  waits[2]()
  assert.deepEqual(Array.from((await cards).pair,r=>r.url),[url,remote])
  const urls=[url,remote,url+"1",remote+"2"]
  const four=ctx.loadRequest({url,detail:true,pairedUrl:remote,extraUrls:urls.slice(2)},{})
  assert.equal(waits.length,8)
  for(const i of [7,4,6,5])waits[i]()
  assert.deepEqual(Array.from((await four).pair,x=>x.url),urls)
  await assert.rejects(ctx.loadRequest({url,detail:true,pairedUrl:remote,extraUrls:[url]},{}))
  let created=0, closed=false
  ctx.chrome.runtime.getURL=file=>"chrome-extension://test/"+file
  ctx.chrome.windows={create:async opts=>{
    assert.equal(opts.focused,false)
    assert.ok(opts.url.endsWith("monitor.html"))
    return {id:++created,tabs:[{id:100+created}]}
  }}
  ctx.chrome.tabs={get:async id=>{
    if(closed)throw Error("No tab with id")
    return {id,windowId:created,url:"chrome-extension://test/monitor.html"}
  },create:async opts=>opts}
  const [left,right]=await Promise.all([ctx.createTaskTab(url),ctx.createTaskTab(url)])
  assert.equal(left.windowId,right.windowId)
  assert.equal(created,1)
  assert.equal((await ctx.createTaskTab(url)).windowId,1)
  closed=true
  const reopened=await Promise.all([ctx.createTaskTab(url),ctx.createTaskTab(url)])
  assert.equal(created,2)
  assert.ok(reopened.every(t=>t.windowId===2))
  const nav = {origin:ctx.location.origin,href:url+"&p=2&context=discard",rel:"next",
      closest:sel=>sel.includes("pagination"),getAttribute:()=>null}
  ok.querySelectorAll=sel=>sel==="a[href]"?[nav]:[]
  const result=ctx.inspectPage(false)
  assert.equal(result.nextPage,2)
  assert.equal(result.nextHref,url+"&p=2")
  assert.equal(result.pager,"link")
  ok.querySelectorAll=()=>[]
  assert.equal(ctx.inspectPage(false).pager,"no-navigation")
  const start=new URL("https://www.avito.ru/rossiya/tovary_dlya_kompyutera/test?q=abc&d=1")
  const candidate=start.href+"&p=2&context=ephemeral"
  const probe={url:start.href,displayedHref:candidate}
  ctx.rememberNext(start,probe)
  assert.equal(probe.displayedHref,undefined)
  assert.equal(ctx.destination(new URL(start.href+"&p=2")),candidate)
  for (const extra of ["&p=3","&p=2&q=other"]) {
    const expected=new URL(start.href+extra)
    if(extra.includes("other"))expected.searchParams.set("q","other")
    assert.equal(ctx.destination(expected),expected.href)
  }
  for (const bad of [candidate.replace("d=1","d=0"),candidate.replace("www.avito.ru","invalid.test")]) {
    ctx.rememberNext(start,{url:start.href,displayedHref:bad})
    assert.equal(ctx.destination(new URL(start.href+"&p=2")),candidate)
  }
  const all=candidate.replace("/rossiya/","/all/")
  ctx.rememberNext(start,{url:all.split("&p=")[0],displayedHref:all})
  assert.equal(ctx.destination(new URL(start.href+"&p=2")),all)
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
  const description=el("Серверная память DDR4 32 GB, две планки по 16 GB с проверкой")
  const seller=el("Магазин комплектующих и оборудования для рабочих станций и серверов")
  seller.closest=()=>({})
  const root={querySelector:()=>null,querySelectorAll:sel=>sel.includes("snippet")?[seller,description]:[]}
  ctx.document={querySelectorAll:()=>[root]}
  assert.equal(ctx.readAvito(false)[0].excerpt,description.innerText)
  description.innerText="Мало текста"
  assert.equal(ctx.readAvito(false)[0].excerpt,null)
  console.log("Offline extension tests passed: restrictions, pagination, seller and shipping")
})().catch(e=>{console.error(e);process.exitCode=1})
