importScripts("avito_dom.js")
let active = false
const wait = ms => new Promise(resolve => setTimeout(resolve, ms))
const label = (text, title) => {
  chrome.action.setBadgeText({text})
  chrome.action.setTitle({title})
}

async function read({url, detail}) {
  if (!["https://www.avito.ru", "https://avito.ru"].includes(new URL(url).origin))
    throw Error("Invalid origin")
  const tab = await chrome.tabs.create({url, active:false})
  try {
    for (let i=0; i<30; ++i) {
      await wait(1000)
      if ((await chrome.tabs.get(tab.id)).status === "complete") break
    }
    await wait(3000)
    const target = {tabId:tab.id}
    const [{result:state}] = await chrome.scripting.executeScript({
      target, func: () => {
        const text = document.title + " " + document.body.innerText.slice(0,500)
        return {url: location.href, blocked:/доступ ограничен|проблема с ip|пройти проверку|проблем с ip|подтвердите, что вы не робот/i.test(text),
          empty:/ничего не найдено|не нашли ни одного объявления/i.test(text)}
      }
    })
    if (state.blocked) return state
    const [{result:data}] = await chrome.scripting.executeScript({
      target, func:globalThis.readAvito, args:[detail]
    })
    return {...state,data}
  } finally {
    const current = await chrome.tabs.get(tab.id).catch(()=>null)
    if (current && !current.active && current.url && new URL(current.url).origin===new URL(url).origin)
      await chrome.tabs.remove(tab.id)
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
    try { reply=await read(request) }
    catch (error) { reply={error:String(error)} }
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
