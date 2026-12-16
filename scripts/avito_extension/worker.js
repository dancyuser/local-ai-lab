importScripts("avito_dom.js")
let active = false
const wait = ms => new Promise(resolve => setTimeout(resolve, ms))
const label = (text, title) => {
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
  let nextPage = null
  if (ready && !detail) {
    const current = Number(new URL(location.href).searchParams.get("p") || 1)
    const nav = document.querySelector('[data-marker="pagination-button/nextPage"],[data-marker="pagination-button/next"]')
    const links = Array.from(document.querySelectorAll('a[href]'))
    for (const link of links) {
      if (link.origin !== location.origin) continue
      if (Number(new URL(link.href).searchParams.get("p")) === current+1 &&
          (link.closest('[data-marker*="pagination"],nav') || link.rel==="next" ||
           /следующ/i.test(link.getAttribute("aria-label") || ""))) nextPage = current+1
    }
    if (!nextPage && nav) nextPage = nav.disabled || nav.getAttribute("aria-disabled")==="true" ? false : current+1
  }
  return {url:location.href, nextPage, manual, blocked:blocked && !ready, ready, empty,
    signal:button?"button":challenge?"captcha":blocked?"restriction":"other"}
}

async function read({url, detail}, port) {
  const expected = new URL(url)
  if (!["https://www.avito.ru", "https://avito.ru"].includes(expected.origin))
    throw Error("Invalid origin")
  const tab = await chrome.tabs.create({url, active:false})
  const target = {tabId:tab.id}
  let handedOff = false
  try {
    for (let i=0; i<30; ++i) {
      await wait(1000)
      if ((await chrome.tabs.get(tab.id)).status === "complete") break
    }
    await wait(3000)
    let transient = 0
    for (;;) {
      const current = await chrome.tabs.get(tab.id).catch(()=>null)
      if (!current || !current.url || new URL(current.url).origin !== expected.origin)
        return handedOff ? {blocked:true, signal:"closed"} : {error:"search tab unavailable"}
      if (current.status === "loading" && transient++<12) {await wait(2000); continue}
      let state
      try {
        const result = await chrome.scripting.executeScript({target,func:inspectPage,args:[detail]})
        state = result[0].result
      } catch (err) {
        if (handedOff && transient++<12) {await wait(2000);continue}
        throw err
      }
      if (state.manual) {
        if (!handedOff) {
          handedOff = true
          label("!", "Авито · пройдите проверку в открытой вкладке")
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
      if (!state.ready && !state.empty && transient++<4) {await wait(2000);continue}
      if (handedOff) label("…","Сбор объявлений")
      const [{result:data}] = await chrome.scripting.executeScript({
        target, func:globalThis.readAvito, args:[detail]
      })
      return {...state,data}
    }
  } finally {
    const current = await chrome.tabs.get(tab.id).catch(()=>null)
    if (!handedOff && current && !current.active && current.url && new URL(current.url).origin===expected.origin)
      await chrome.tabs.remove(tab.id).catch(()=>{})
  }
}

function start() {
  if (active) return
  active = true
  label("…","Сбор объявлений")
  const port = chrome.runtime.connectNative("org.localailab.avito")
  port.onDisconnect.addListener(() => {
    if (active) label("ERR",chrome.runtime.lastError?.message || "Потеряно соединение")
    active=false
  })
  port.onMessage.addListener(async request => {
    if (request.done) {
      active=false
      label(({ok:"OK",blocked:"IP",partial:"±"})[request.status] || "ERR",
            "Срез №"+request.run+" · "+request.status+" · Нажмите для запуска")
      port.disconnect()
      return
    }
    let reply
    label("…","Сбор объявлений")
    try { reply=await read(request,port) }
    catch (error) { reply={error:String(error)} }
    if (reply.blocked) label("IP","Авито · ожидание следующей попытки")
    port.postMessage(reply)
  })
}
async function schedule() {
  if (!await chrome.alarms.get("hourly"))
    await chrome.alarms.create("hourly",{periodInMinutes:60})
}
chrome.runtime.onInstalled.addListener(async () => {await schedule(); start()})
chrome.runtime.onStartup.addListener(schedule)
chrome.alarms.onAlarm.addListener(a => {if(a.name==="hourly") start()})
chrome.action.onClicked.addListener(start)
