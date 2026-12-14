"use strict";

(() => {
  if (window.__BOSS_STUDIO_PASSIVE_TAP__) return;
  window.__BOSS_STUDIO_PASSIVE_TAP__ = true;

  const TARGET_URL_RE = /\/wapi\/zpgeek\/(?:search\/joblist|pc\/recommend\/job\/list|job\/detail|job\/card)\.json/i;
  const PUA_RE = /[\uE000-\uF8FF]/;

  function cleanPlainSalary(val) {
    const s = String(val || "").trim();
    if (!s || PUA_RE.test(s) || !/\d/.test(s)) return "";
    return s;
  }

  function extractItemsFromPayload(json) {
    if (!json || typeof json !== "object") return [];
    const zp = json.zpData;
    if (!zp || typeof zp !== "object") return [];

    const out = [];
    const pushJobObj = (raw) => {
      if (!raw || typeof raw !== "object") return;
      const encId = String(raw.encryptJobId || "").trim();
      if (!encId) return;
      const salary = cleanPlainSalary(raw.salaryDesc);
      const locParts = [raw.cityName, raw.areaDistrict, raw.businessDistrict]
        .map((x) => String(x || "").trim())
        .filter(Boolean);
      const item = {
        encrypt_job_id: encId,
        salary,
        salary_source: salary ? "api_passive" : "",
        location: locParts.join("·"),
        company_industry: String(raw.brandIndustry || "").trim(),
        company_scale: String(raw.brandScaleName || "").trim(),
        company_stage: String(raw.brandStageName || "").trim(),
        boss_title: String(raw.bossTitle || "").trim(),
        boss_active_status: String(raw.activeTimeDesc || (raw.bossOnline ? "在线" : "")).trim(),
        goldHunter: Boolean(raw.goldHunter),
        proxyJob: Boolean(raw.proxyJob),
        atsDirectPost: Boolean(raw.atsDirectPost),
        anonymous: Boolean(raw.anonymous),
        job_status: raw.jobValidStatus === 2 || raw.jobValidStatus === 0 ? "closed" : "open",
      };
      if (item.salary || item.location || item.company_industry || item.company_scale || item.company_stage || item.boss_active_status) {
        out.push(item);
      }
    };

    if (Array.isArray(zp.jobList)) {
      for (const j of zp.jobList) pushJobObj(j);
    }
    if (zp.jobInfo && typeof zp.jobInfo === "object") {
      const info = zp.jobInfo;
      const brand = zp.brandComInfo || {};
      const boss = zp.bossInfo || {};
      const encId = String(info.encryptId || info.encryptJobId || "").trim();
      if (encId) {
        const salary = cleanPlainSalary(info.salaryDesc);
        const locParts = [info.locationName, info.areaDistrict, info.businessDistrict]
          .map((x) => String(x || "").trim())
          .filter(Boolean);
        out.push({
          encrypt_job_id: encId,
          salary,
          salary_source: salary ? "api_passive" : "",
          location: locParts.join("·"),
          work_address: String(info.address || "").trim(),
          company_industry: String(brand.industryName || "").trim(),
          company_scale: String(brand.scaleName || "").trim(),
          company_stage: String(brand.stageName || "").trim(),
          company_intro: String(brand.introduce || "").trim().slice(0, 4000),
          company_full_name: String(brand.comName || "").trim(),
          established_date: String(brand.establishTime || brand.foundDate || "").trim(),
          registered_capital: String(brand.regCapital || brand.registeredCapital || "").trim(),
          boss_title: String(boss.title || "").trim(),
          boss_active_status: String(boss.activeTimeDesc || (boss.bossOnline ? "在线" : "")).trim(),
          goldHunter: Boolean(info.goldHunter || boss.goldHunter),
          proxyJob: Boolean(info.proxyJob),
          atsDirectPost: Boolean(info.atsDirectPost),
          anonymous: Boolean(info.anonymous),
          job_status: info.jobValidStatus === 2 || info.jobValidStatus === 0 ? "closed" : "open",
        });
      }
    }
    if (zp.jobCard && typeof zp.jobCard === "object") {
      pushJobObj(zp.jobCard);
    }
    return out;
  }

  function emitItems(items) {
    if (!items || !items.length) return;
    try {
      window.postMessage(
        {
          __bossStudioTap: true,
          items,
        },
        window.location.origin
      );
    } catch {
      // Ignore cross-origin or detached window errors.
    }
  }

  // Passive read-only tap on fetch
  if (typeof window.fetch === "function") {
    const origFetch = window.fetch;
    window.fetch = function (...args) {
      const reqUrl = typeof args[0] === "string" ? args[0] : (args[0] && args[0].url) || "";
      const promise = origFetch.apply(this, args);
      if (TARGET_URL_RE.test(reqUrl)) {
        promise
          .then((resp) => {
            if (!resp || !resp.ok) return;
            return resp.clone().json().then((data) => {
              emitItems(extractItemsFromPayload(data));
            });
          })
          .catch(() => {});
      }
      return promise;
    };
  }

  // Passive read-only tap on XMLHttpRequest
  if (typeof window.XMLHttpRequest === "function") {
    const origOpen = XMLHttpRequest.prototype.open;
    const origSend = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function (method, url, ...rest) {
      this.__bossStudioTapUrl = typeof url === "string" ? url : "";
      return origOpen.call(this, method, url, ...rest);
    };
    XMLHttpRequest.prototype.send = function (...args) {
      if (this.__bossStudioTapUrl && TARGET_URL_RE.test(this.__bossStudioTapUrl)) {
        this.addEventListener(
          "load",
          () => {
            try {
              if (this.status >= 200 && this.status < 300 && typeof this.responseText === "string") {
                const data = JSON.parse(this.responseText);
                emitItems(extractItemsFromPayload(data));
              }
            } catch {
              // Ignore non-JSON payloads.
            }
          },
          { once: true }
        );
      }
      return origSend.apply(this, args);
    };
  }
})();
