import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { stripTypeScriptTypes } from "node:module";
import vm from "node:vm";

const source = stripTypeScriptTypes(readFileSync(new URL("../supabase/functions/send-email-test/index.ts",import.meta.url),"utf8"));
const synthetic = "a".repeat(64);
function setup(overrides={}) {
  let handler, providerCalls=0;
  const env={EMAIL_TEST_ENABLED_V2:"false",EMAIL_TEST_TOKEN_V2:synthetic,
    EMAIL_TEST_RECIPIENT:"test@example.invalid",RESEND_API_KEY:"fixture-only",...overrides};
  vm.runInNewContext(source,{Response,AbortSignal,Deno:{env:{get:k=>env[k]},serve:f=>{handler=f}},
    fetch:async()=>{providerCalls++;throw new Error("network forbidden");}});
  return {request:(mode="verify",token=synthetic,method="POST")=>handler(new Request("https://example.invalid",{method,headers:{"x-email-test-mode":mode,"x-email-test-token":token}})),calls:()=>providerCalls};
}
test("rotated token verification never calls provider",async()=>{
  const x=setup();const r=await x.request();
  assert.equal(r.status,200);assert.deepEqual(await r.json(),{verified:true,send_enabled:false,provider_called:false});
  assert.equal(x.calls(),0);
});
test("invalid token, old token and missing V2 token denied",async()=>{
  for(const [env,token] of [[{},"b".repeat(64)],[{},""],[{EMAIL_TEST_TOKEN_V2:undefined,EMAIL_TEST_TOKEN:synthetic},synthetic]]){
    const x=setup(env);assert.equal((await x.request("verify",token)).status,403);assert.equal(x.calls(),0);
  }
});
test("send disabled, invalid mode and wrong method",async()=>{
  const x=setup();assert.equal((await x.request("send")).status,503);
  assert.equal((await x.request("other")).status,400);
  assert.equal((await x.request("verify",synthetic,"GET")).status,405);
  assert.equal(x.calls(),0);
});
test("verify requires explicitly disabled flag and valid configuration",async()=>{
  for(const env of [{EMAIL_TEST_ENABLED_V2:"true"},{EMAIL_TEST_ENABLED_V2:undefined},{RESEND_API_KEY:undefined},{EMAIL_TEST_RECIPIENT:"invalid"}]){
    const x=setup(env);assert.equal((await x.request()).status,503);assert.equal(x.calls(),0);
  }
});
