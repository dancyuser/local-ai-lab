importScripts("avito_dom.js","avito_filters.js")
let active = false
const wait = ms => new Promise(resolve => setTimeout(resolve, ms))
let opening=null, anchor=null
let display={status:"Ожидание", title:"Авито", at:Date.now()}
function publish(change) {
  display={...display,...change,at:Date.now()}
  chrome.runtime.sendMessage?.({monitor:display}).catch(()=>{})
}
chrome.runtime.onMessage?.addListener((message,sender,sendResponse)=>{
  if (sender.id===chrome.runtime.id && message.readMonitor) sendResponse(display)
})

async function dedicatedWindow() {
  if (opening) return opening
  opening=(async()=>{
    const monitor=chrome.runtime.getURL("monitor.html")
    if (anchor) {
      const tab=await chrome.tabs.get(anchor.id).catch(()=>null)
      if (tab && tab.windowId===anchor.windowId && (!tab.url || tab.url===monitor)) return anchor.windowId
      anchor=null
    }
    if (chrome.runtime.getContexts) {
      const views=await chrome.runtime.getContexts({contextTypes:["TAB"],documentUrls:[monitor]})
      const old=views.find(v=>!v.incognito && v.windowId>=0 && v.tabId>=0)
      if (old) {
        anchor={id:old.tabId,windowId:old.windowId}
        return old.windowId
      }
    }
    const win=await chrome.windows.create({url:monitor,type:"normal",focused:false})
    const tab=win.tabs?.[0] || (await chrome.tabs.query({windowId:win.id}))[0]
    if (!tab || !Number.isInteger(win.id)) throw Error("Не удалось создать окно сборщика")
    anchor={id:tab.id,windowId:win.id}
    return win.id
  })()
  try {return await opening} finally {opening=null}
}

async function createTaskTab(url) {
  for (let attempt=0;attempt<2;attempt++) {
    const windowId=await dedicatedWindow()
    try {return await chrome.tabs.create({url,windowId,active:false})}
    catch(err) {
      if(attempt || !/window/i.test(String(err))) throw err
      if(anchor?.windowId===windowId) anchor=null
    }
  }
}

const label = (text, title) => {
  publish({status:title})
  chrome.action.setBadgeText({text})
  chrome.action.setTitle({title})
}

// Runs only in the extension's own Avito tab. No interaction with the challenge.
function inspectPage(detail) {
  const visible = el => {
    const rect = el.getBoundingClientRect()
    const style = getComputedStyle(el)
    return rect.width > 0 && rect.height > 0 && style.display !== "none" &&
      style.visibility !== "hidden" && style.opacity !== "0"
  }
  const text = document.body.innerText.slice(0, 1800).replace(/\s+/g," ")
  const title = document.title
  const blocked = /доступ ограничен|проблем[аы]? с ip|проблем с ip|подтвердите, что вы не робот|проверка безопасности|captcha/i.test(
    title+" "+text.slice(0,450))
  const ready = !!document.querySelector(detail
    ? '[data-marker="item-view/item-description"],[data-marker="item-view/description"],[data-marker="item-view/item-params"]'
    : '[data-marker="item"]')
  const button = Array.from(document.querySelectorAll(
    'button,a,[role="button"],input[type="submit"],[data-marker*="captcha"]'
  )).some(el => visible(el) && !el.disabled && el.getAttribute("aria-disabled")!=="true" &&
    /пройти проверку|начать проверку|я не робот|подтвердить,? что я не робот/i.test(
      [el.innerText,el.value,el.getAttribute("aria-label")].join(" ")))
  const challenge = Array.from(document.querySelectorAll(
    'iframe[src*="captcha" i],iframe[title*="captcha" i],iframe[title*="challenge" i],input[name*="captcha" i],img[src*="captcha" i],[data-marker*="captcha" i] canvas'
  )).some(visible)
  const manual = !ready && (button || challenge)
  const empty = /ничего не найдено|не нашли ни одного объявления|по вашему запросу нет объявлений/i.test(text)
  let nextPage = null, currentPage = null, lastPage = null, nextHref = null, pager = "unknown"
  let displayedHref=null
  if (!detail && empty) {
    nextPage = false
    pager = "empty"
  } else if (ready && !detail) {
    const current = Number(new URL(location.href).searchParams.get("p") || 1)
    const nodes = Array.from(document.querySelectorAll('[data-marker*="pagination" i],nav[aria-label*="траниц"],[class*="pagination" i]'))
    const links = Array.from(document.querySelectorAll('a[href]'))
    const numbers = new Set()
    for (const el of nodes) {
      const marker = el.getAttribute("data-marker")||""
      if (el.getAttribute("aria-current")==="page" || el.getAttribute("aria-current")==="true" ||
          /currentPage/i.test(marker)) {
        const n=Number(el.innerText?.trim())
        if (Number.isInteger(n) && n>0) currentPage=n
      }
    }
    const actual = currentPage || current
    for (const link of links) {
      if (link.origin!==location.origin || link.closest('[data-marker="item"]')) continue
      const u = new URL(link.href)
      const n = Number(u.searchParams.get("p"))
      if (!Number.isInteger(n) || n<1) continue
      if (!(link.closest('[data-marker*="pagination" i],[class*="pagination" i],nav') ||
          link.rel==="next" || /следующ/i.test(link.getAttribute("aria-label")||""))) continue
      numbers.add(n)
      if (n===actual+1) {
        nextPage=n
        displayedHref=link.href
        // Only a public listing URL. Drop transient context and tracking parameters.
        for (const k of Array.from(u.searchParams.keys())) if(!["p","q","s","pmax","pmin","f","d","localPriority","cd"].includes(k)) u.searchParams.delete(k)
        nextHref=u.origin+u.pathname+u.search
      }
    }
    const nav=nodes.find(el=>/next/i.test(el.getAttribute("data-marker")||""))
    if (numbers.size) lastPage=Math.max(actual,...numbers)
    if (nextPage) pager="link"
    else if (nav && !(nav.disabled || nav.getAttribute("aria-disabled")==="true")) {
      nextPage=actual+1
      pager="button"
    } else if (nav || (currentPage && numbers.size && lastPage===currentPage)) {
      nextPage=false
      pager="last"
    } else if (!nodes.length && !numbers.size) pager="no-navigation"
  }
  const unavailable=detail && (/объявление (?:снято с публикации|удалено|закрыто|неактивно|завершено|больше не доступно)|срок размещения ист[её]к|товар уже продан/i.test(title+" "+(ready?"":text.slice(0,360))) ||
    !!document.querySelector('[data-marker="item-view/closed-warning"],[data-marker="item-view/item-closed"]'))
  const loading=detail && (document.readyState==="loading" || !!document.querySelector('[data-marker="item-view"] [aria-busy="true"]'))
  return {url:location.href, unavailable,loading, displayedHref,nextPage,currentPage,lastPage,nextHref,pager, manual, blocked:blocked && !ready, ready, empty,
    signal:button?"button":challenge?"captcha":blocked?"restriction":"other"}
}

// Keep the actual link (including Avito's transient context) only inside this worker.
const continuation = new Map()
function routeKey(u) {
  return JSON.stringify([u.origin,u.pathname,...["q","d","s","pmax","f"].map(k=>u.searchParams.get(k))])
}
function rememberNext(expected,state) {
  const raw=state.displayedHref
  delete state.displayedHref
  if (!raw) return
  const next=new URL(raw), current=new URL(state.url)
  const n=Number(expected.searchParams.get("p")||1)
  if (next.origin!==expected.origin || current.origin!==expected.origin ||
      next.username || next.password || next.pathname!==current.pathname ||
      (next.pathname.split("/")[1]!==expected.pathname.split("/")[1] &&
        !(expected.pathname.startsWith("/rossiya/") && next.pathname.startsWith("/all/"))) ||
      !next.pathname.includes("/tovary_dlya_kompyutera/") ||
      (expected.searchParams.get("d")==="1" && next.searchParams.get("d")!=="1") ||
      Number(state.currentPage||current.searchParams.get("p")||1)!==n ||
      next.searchParams.get("p")!==String(n+1)) return
  continuation.set(routeKey(expected),next)
}
function destination(expected) {
  const next=continuation.get(routeKey(expected))
  if (next && next.searchParams.get("p")===expected.searchParams.get("p")) return next.href
  return expected.href
}

const checks = new Map()
function highlightCheck(tab) {
  // Keep one challenge selected until it is resolved. Do not steal desktop focus.
  chrome.tabs.update(tab.id,{active:true,highlighted:true}).catch(()=>{})
  chrome.windows.update(tab.windowId,{drawAttention:true}).catch(()=>{})
  label("!", "Авито · пройдите проверку в открытой вкладке")
  publish({checking:true,title:"Нужна ручная проверка",scope:"Вкладок с проверкой — "+checks.size})
}

async function runScript(options) {
  // Chrome may never resolve an injection into a frozen renderer.
  let timer
  try {
    return await Promise.race([
      chrome.scripting.executeScript(options),
      new Promise((_,reject)=>{
        timer=setTimeout(()=>reject(Error("Нет ответа вкладки за 60 секунд")),60000)
      })
    ])
  } finally { clearTimeout(timer) }
}

let manualCount=0
let retained=null
async function nextTab(expected,opened) {
  const prior=retained
  retained=null
  if (prior) {
    const tab=await chrome.tabs.get(prior.id).catch(()=>null)
    if (tab && !tab.active && tab.url===prior.url) {
      if (opened===prior.href && routeKey(expected)===prior.key) {
        const click=await runScript({target:{tabId:prior.id},args:[prior.href],func:href=>{
          const link=Array.from(document.querySelectorAll("a[href]")).find(a=>a.href===href &&
            a.getClientRects().length && !a.closest('[data-marker="item"]'))
          if (!link) return false
          link.click()
          return true
        }}).catch(()=>null)
        if (click?.[0]?.result) {
          await wait(1200)
          return tab
        }
      }
      await chrome.tabs.remove(prior.id).catch(()=>{})
    }
  }
  return createTaskTab(opened)
}

function boardWithoutRating(expected,actual,filters) {
  const tokens=new URL(actual).searchParams.getAll("f")
  return filters.path.endsWith("/materinskie_platy") &&
    filters.missing.length===1 && filters.missing[0]==="f" &&
    filters.controls.f===undefined && tokens.length===1 &&
    !!tokens[0] && tokens[0]===expected.searchParams.get("f")
}

async function read({url, detail, keepNext}, port) {
  const expected = new URL(url)
  if (!["https://www.avito.ru", "https://avito.ru"].includes(expected.origin))
    throw Error("Invalid origin")
  const opened=detail ? url : destination(expected)
  const tab = await nextTab(expected,opened)
  const target = {tabId:tab.id}
  let handedOff = false
  try {
    const poll=detail ? 250 : 1000
    for (let i=0; i<30000/poll; ++i) {
      await wait(poll)
      if ((await chrome.tabs.get(tab.id)).status === "complete") break
    }
    await wait(detail ? 400 : 1400)
    let transient = 0
    const attempts=[]
    let filters
    for (;;) {
      const current = await chrome.tabs.get(tab.id).catch(()=>null)
      if (!current || !current.url || new URL(current.url).origin !== expected.origin)
        return handedOff ? {blocked:true, signal:"closed"} : {error:"search tab unavailable"}
      if (current.status === "loading" && transient++<12) {await wait(2000); continue}
      let state
      try {
        const result = await runScript({target,func:inspectPage,args:[detail]})
        state = result[0].result
      } catch (err) {
        if (handedOff && transient++<12) {await wait(2000);continue}
        throw err
      }
      if (state.manual) {
        if (!handedOff) {
          handedOff = true
          manualCount++
          checks.set(tab.id,tab)
          highlightCheck(checks.values().next().value)
          port.postMessage({manual:true, signal:state.signal})

        }
        transient=0
        await wait(3000)
        continue
      }
      if (state.blocked) {
        if (transient++<2) {await wait(2000);continue}
        return {blocked:true,signal:state.signal}
      }
      if (detail && state.unavailable) return {error:"listing unavailable",collectorWindow:tab.windowId}
      if (!state.ready && !state.empty && transient++<4) {await wait(2000);continue}
      // Even when late cards appear between inspection and extraction, never
      // return cards with absent or stale filter evidence from an earlier DOM.
      if (!detail && expected.searchParams.has("pmax")) {
        const inspect=async repair=>(await runScript({target,func:globalThis.avitoFilters,args:[expected.href,repair]}))[0].result
        filters=await inspect(false)
        // The board search can keep the requested token but offer no rating
        // control. Recheck the live controls before using per-row screening.
        if (state.ready && !attempts.length && boardWithoutRating(expected,state.url,filters)) {
          await wait(1200)
          filters=await inspect(false)
          if (boardWithoutRating(expected,state.url,filters)) {
            attempts.push({method:"reinspect",missing:["f"]})
            filters.evidence.f="local"
            filters.missing=[]
          }
        }
        if (filters.missing.length && !attempts.length && !handedOff) {
          const check=await inspect(true)
          if (check.edited) {
            attempts.push({method:"controls",missing:check.missing})
            // An asynchronously applied filter may not have a submit button.
            // Never restore the pre-edit URL just because the button was absent.
            await wait(1600)
            const now=await chrome.tabs.get(tab.id)
            if (now.status==="complete" && now.url===state.url) {
              const submit=await runScript({target,func:globalThis.applyAvitoFilters,args:[]}).catch(()=>null)
              attempts[0].submitted=!!submit?.[0]?.result
            }
            await wait(3500)
            const latest=await chrome.tabs.get(tab.id)
            if (latest.status==="complete" && latest.url===state.url && !attempts[0].submitted)
              attempts[0].unchanged=true
            transient=0
            continue
          }
          if (!check.missing.includes("p") && (expected.href!==state.url || check.missing.includes("f")) && !current.active) {
            attempts.push({method:"url",missing:check.missing})
            await wait(2500)
            const fresh=await chrome.tabs.get(tab.id)
            if (fresh.url!==state.url || fresh.active) return {error:"collector tab changed"}
            await chrome.tabs.update(tab.id,{url:expected.href})
            await wait(3500)
            transient=0
            continue
          }
        }
        if (attempts.length===1 && attempts[0].method==="controls" &&
            filters.missing.length===1 && filters.missing[0]==="p" && !current.active) {
          const back=new URL(state.url)
          back.searchParams.set("p",expected.searchParams.get("p")||"1")
          attempts.push({method:"page",missing:["p"]})
          await chrome.tabs.update(tab.id,{url:back.href})
          await wait(3500)
          transient=0
          continue
        }
        if (attempts[0]?.unchanged && attempts[0].missing.includes("f") && !filters.missing.includes("f"))
          filters.missing.push("f")
        // Some motherboard pages expose no seller rating control. Keep only
        // locally verified ratings, with explicit provenance, after URL repair.
        if (filters.missing.length===1 && filters.missing[0]==="f" &&
            ((filters.controls.f===undefined && filters.path.endsWith("/materinskie_platy") &&
              attempts.some(a=>a.method==="url")) ||
             (filters.path.endsWith("/komplektuyuschie") && attempts.some(a=>a.method==="controls")))) {
          filters.evidence.f="local"
          filters.missing=[]
        }
        filters.attempts=attempts
        if (filters.missing.length) return {url:state.url,filters,error:"filters unconfirmed: "+filters.missing.join(",")}
      }

      const [{result:data}] = await runScript({
        target, func:globalThis.readAvito, args:[detail]
      })
      if (!detail) {
        const currentTab=await chrome.tabs.get(tab.id)
        if (currentTab.url!==state.url || currentTab.status!=="complete") return {error:"search changed while reading"}
        if (!data.length && !state.empty)
          return {error:"unknown search layout",filters,url:state.url}
        rememberNext(expected,state)
        const next=continuation.get(routeKey(expected))
        if (keepNext && state.nextPage && next && next.searchParams.get("p")===String(state.nextPage))
          retained={id:tab.id,url:state.url,href:next.href,key:routeKey(expected)}
      }
      // Preserve the longer hydration window where seller or product fields arrive late.
      if (detail && (!data.description || !data.attributes || !data.currentTitle ||
          !data.currentPrice || !data.rating || data.reviews==null)) {
        await wait(1100)
        const [again]=await runScript({target,func:globalThis.readAvito,args:[true]})
        const final=await chrome.tabs.get(tab.id)
        if (final.url!==state.url) return {error:"listing redirected"}
        for (const [k,v] of Object.entries(again.result)) if (v!=null && v!=="") data[k]=v
      }
      if (detail && !data.description && !data.attributes) {
        return {error:current.status==="loading"||state.loading?"listing incomplete":
          state.ready?"listing empty fields":"listing unknown layout"}
      }
      return {...state,data,filters,collectorWindow:tab.windowId,via:opened===url?"request":"displayed"}
    }
  } finally {
    if (handedOff) {
      checks.delete(tab.id)
      if (checks.size) highlightCheck(checks.values().next().value)
      else {
        chrome.windows.update(tab.windowId,{drawAttention:false}).catch(()=>{})
        label("…","Сбор объявлений")
        publish({checking:false,title:"Сбор объявлений",scope:""})
      }
    }
    const current = await chrome.tabs.get(tab.id).catch(()=>null)
    if (retained?.id!==tab.id && !handedOff && current && !current.active && current.url && new URL(current.url).origin===expected.origin)
      await chrome.tabs.remove(tab.id).catch(()=>{})
  }
}

async function loadRequest(request,port) {
  async function one(url,index) {
    const started=Date.now()
    try {
      const reply=await read({url,detail:request.detail,keepNext:request.keepNext},port)
      const result={...reply,elapsed:Date.now()-started}
      if (request.streamDetails && request.detail && request.pairedUrl && reply.data && !reply.error && !reply.blocked)
        port.postMessage({part:index,reply:result})
      return result
    } catch (error) {return {error:String(error)}}
  }
  if (!request.pairedUrl) return one(request.url)
  const started=Date.now()
  const urls=[request.url,request.pairedUrl,...(request.detail?request.extraUrls||[]:[])]
  if (request.rolling && request.streamDetails && request.detail) {
    if (urls.length>8 || new Set(urls).size!==urls.length ||
        !Number.isFinite(request.period) || request.period<15000) throw Error("Invalid rolling plan")
    const pair=[],starts=[]
    let cursor=0, stopped=false
    const beforeCheck=manualCount
    async function slot() {
      let due=0
      while (!stopped && cursor<urls.length) {
        if (due>Date.now()) await wait(due-Date.now())
        if (stopped || manualCount!==beforeCheck || checks.size || cursor>=urls.length) return
        const index=cursor++
        starts[index]=Date.now()-started
        due=Date.now()+request.period
        const answer=await one(urls[index],index)
        pair[index]=answer
        if (answer.blocked || (answer.error && !answer.error.startsWith("listing ")) || answer.elapsed>=25000 || checks.size) stopped=true
      }
    }
    await Promise.all([slot(),slot()])
    return {pair,elapsed:Date.now()-started,starts}
  }
  if (urls.length>4 || new Set(urls).size!==urls.length) throw Error("Invalid batch")
  const pair=await Promise.all(urls.map(one))
  return {pair,elapsed:Date.now()-started}
}

let wakePending=0, hourlyPending=false
function start() {
  if (active) return
  if (globalThis.navigator?.onLine===false) {
    chrome.alarms.create("online-retry",{delayInMinutes:1})
    return
  }
  wakePending=0
  hourlyPending=false
  continuation.clear()
  active = true
  label("…","Сбор объявлений")
  const port = chrome.runtime.connectNative("org.localailab.avito")
  let complete=false
  port.onDisconnect.addListener(() => {
    if (complete) return
    label("ERR",chrome.runtime.lastError?.message || "Потеряно соединение")
    active=false
    chrome.alarms.create("native-retry",{delayInMinutes:5})
  })
  port.onMessage.addListener(async request => {
    if (request.done) {
      complete=true
      active=false
      label(({ok:"OK",blocked:"IP",partial:"±"})[request.status] || "ERR",
            "Срез №"+request.run+" · "+request.status+" · Следующий запуск автоматически")
      port.disconnect()
      if (request.status==="failed")
        chrome.alarms.create("native-retry",{delayInMinutes:5})
      else if (hourlyPending || (wakePending && Date.now()-wakePending<180000 && request.status==="partial"))
        chrome.alarms.create("online-retry",{delayInMinutes:1})
      return
    }
    let reply
    label("…","Сбор объявлений")
    const u=new URL(request.url)
    const region=u.pathname.startsWith("/rossiya/")?"Россия":"Санкт-Петербург"
    const job=request.rolling?"Две независимые вкладки":request.detail?(request.pairedUrl?(2+(request.extraUrls?.length||0))+" карточки параллельно":"Карточка объявления"):(u.searchParams.get("q")||"Поиск")
    const part=url=>(new URL(url).searchParams.get("p")||"1")
    const scope=request.detail?"Описание и характеристики":request.pairedUrl?
      "СПб · стр. "+part(request.url)+"   /   РФ · стр. "+part(request.pairedUrl):
      region+" · стр. "+part(request.url)
    publish({title:job,scope,progress:request.progress})
    try { reply=await loadRequest(request,port) }
    catch (error) { reply={error:String(error)} }
    if (reply.blocked || reply.pair?.some(r=>r.blocked)) label("IP","Авито · ожидание следующей попытки")
    port.postMessage({...reply,rollingSupported:true})
  })
}
async function schedule() {
  if (!await chrome.alarms.get("resume-check"))
    await chrome.alarms.create("resume-check",{periodInMinutes:1})
  if (!await chrome.alarms.get("hourly"))
    await chrome.alarms.create("hourly",{periodInMinutes:60})
}
chrome.runtime.onInstalled.addListener(async () => {await schedule(); start()})
chrome.runtime.onStartup.addListener(async () => {await schedule(); start()})
chrome.alarms.onAlarm.addListener(a => {
  if (a.name==="hourly" && active) hourlyPending=true
  else if (a.name==="hourly" || a.name==="online-retry" || a.name==="native-retry") start()
  if (a.name==="resume-check" && Date.now()-a.scheduledTime>90000) {
    if (active) wakePending=Date.now()
    else start()
  }
})
chrome.action.onClicked.addListener(start)
