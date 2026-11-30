Deno.serve(async (req) => {
 const reply=(status:number,data:unknown)=>Response.json(data,{status,headers:{"Cache-Control":"no-store"}});
 if(req.method!=="POST") return reply(405,{error:"method_not_allowed"});
 const mode=req.headers.get("x-email-test-mode") ?? "send";
 const enabled=Deno.env.get("EMAIL_TEST_ENABLED_V2");
 if(mode!=="verify" && mode!=="send") return reply(400,{error:"invalid_mode"});
 if(mode==="send" && enabled!=="true") return reply(503,{error:"test_disabled"});
 if(mode==="verify" && enabled!=="false") return reply(503,{error:"verification_requires_disabled_send"});
 const token=Deno.env.get("EMAIL_TEST_TOKEN_V2");
 const supplied=req.headers.get("x-email-test-token") ?? "";
 if(!token || !/^[a-f0-9]{64}$/.test(token) || !/^[a-f0-9]{64}$/.test(supplied)) return reply(403,{error:"forbidden"});
 let diff=0;
 for(let i=0;i<64;i++) diff |= token.charCodeAt(i)^supplied.charCodeAt(i);
 if(diff!==0) return reply(403,{error:"forbidden"});
 const recipient=Deno.env.get("EMAIL_TEST_RECIPIENT");
 if(!recipient || !/^[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+$/.test(recipient) || recipient.length>254) return reply(503,{error:"missing_configuration"});
 const key=Deno.env.get("RESEND_API_KEY");
 if(!key) return reply(503,{error:"missing_configuration"});
 // Authenticated verification never calls the email provider.
 if(mode==="verify") return reply(200,{verified:true,send_enabled:false,provider_called:false});
 try {
 const r=await fetch("https://api.resend.com/emails",{method:"POST",headers:{"Authorization":"Bearer "+key,"Content-Type":"application/json","Idempotency-Key":"delmon-lavlah-staging-email-test-20261129"},body:JSON.stringify({from:"Delmon Lavlah <noreply@mail.delmon.mn>",to:[recipient],subject:"Delmon Lavlah — Email Test",text:"Delmon Lavlah Staging email integration test."}),signal:AbortSignal.timeout(10000)});
 if(!r.ok) return reply(502,{error:"provider_rejected",provider_status:r.status});
 const data=await r.json(); return reply(200,{accepted:true,id:data.id});
 } catch {return reply(502,{error:"provider_unavailable"});}
});