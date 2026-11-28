// Uses the test account service and only clicks provider buttons on the loopback fixture.
import assert from "node:assert/strict";
import {randomUUID} from "node:crypto";
import {cp,mkdir,readFile,writeFile} from "node:fs/promises";
import {resolve} from "node:path";
import {chromium} from "playwright";

const app = "http://localhost:3000";
const fixture = "http://127.0.0.1:4173";
const directory=resolve(".runtime","journey-"+randomUUID());
const ext=resolve(directory,"extension");
await mkdir(directory,{recursive:true});
await cp("extension/dist",ext,{recursive:true});
const file=resolve(ext,"manifest.json");
const manifest=JSON.parse(await readFile(file,"utf8"));
manifest.host_permissions=["http://127.0.0.1/*"];
await writeFile(file,JSON.stringify(manifest));
const context=await chromium.launchPersistentContext(resolve(directory,"profile"),{
  executablePath:process.env.CHROMIUM_TEST_EXECUTABLE||chromium.executablePath(),headless:true,
  args:["--disable-extensions-except="+ext,"--load-extension="+ext],ignoreDefaultArgs:["--disable-extensions"],
});
try {
  const page=context.pages()[0];
  page.setDefaultTimeout(90000);
  const token=(await readFile(".runtime/fixture-session","utf8")).trim();
  // Use the guest shell for SSR and a signed, provisioned test account for the API.
  await page.goto(app+"/sign-in");
  await page.getByRole("button",{name:"Try Interactive Demo"}).click();
  await page.waitForURL("**/dashboard");
  await context.route(app+"/api/v1/**", async route=>{
    await route.continue({headers:{...route.request().headers(),authorization:"Bearer "+token}});
  });
  await page.reload();
  await page.getByRole("link",{name:"Lower my monthly spend"}).click();
  await page.getByPlaceholder("Keep my music and cloud backups").fill("Keep my music and cloud backups");
  await page.getByRole("button",{name:"Use four controlled fixture accounts"}).click();
  await page.getByLabel("Video Plus",{exact:true}).waitFor();
  const started=Date.now();
  await page.getByRole("button",{name:"Check my options"}).click();
  let clicks=0, reviews=0, previous="";
  for(let i=0; i<420;i++) {
    const text=await page.locator("main").innerText().catch(()=>page.locator("body").innerText());
    if(text.includes("Cancellation scheduled") && text.includes("Downgrade scheduled") && text.includes("£24.00/month")) {
      assert.equal(clicks,2);
      console.log(JSON.stringify({elapsedSeconds:(Date.now()-started)/1000,proposalReviews:reviews,providerClicks:clicks}));
      break;
    }
    const statuses=await page.getByRole("status").allTextContents();
    const alerts=await page.getByRole("alert").allTextContents();
    const summary=JSON.stringify([statuses,alerts]);
    if(previous!==summary){console.log(summary);previous=summary;}
    if(alerts.some(a=>a.trim())||statuses.includes("Needs verification")) throw Error("Fixture journey stopped: "+summary);
    const review=page.getByRole("button",{name:"Review selected changes"});
    if(!reviews && await review.isVisible()&&await review.isEnabled()&&text.includes("£58.00 projected")&&text.includes("Lose team sharing")){
      await review.click();reviews++;
    }
    const open=page.getByRole("button",{name:"Open provider tab"});
    if(reviews && await open.isVisible()){
      const row=open.locator("..");
      const label=await row.innerText();
      const service=label.includes("Design Pro")?"design":"video";
      const owned=context.pages().find(p=>p.url().startsWith(fixture+"/"+service+"/"));
      assert.ok(owned,"Expected a task-owned fixture tab");
      const button=owned.getByRole("button",{name:service==="video"?"Confirm cancellation":"Confirm downgrade to Basic"});
      if(await button.isVisible()){await button.click();clicks++;}
    }
    if(i===419)throw Error("Timed out waiting for both verified changes.");
    await page.waitForTimeout(1000);
  }
} finally {await context.close();}
