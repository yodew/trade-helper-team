import { expect, type Page, type TestInfo } from '@playwright/test';
import { execFileSync } from 'node:child_process';

export async function verifyMailWorkflow(page: Page, headers: Record<string,string>, evidence: TestInfo) {
  async function post(path: string, data: unknown) {
    const response = await page.request.post('/api/v1/' + path, {headers,data});
    expect(response.ok(), await response.text()).toBeTruthy();
    return response.json();
  }
  for (let index=0; index<53; index++) {
    const contacts = index === 52 ? [] : [{name:'Buyer',email:`qa${String(index).padStart(2,'0')}@example.com`}];
    if (index===0) contacts.push({name:'Second',email:'extra@example.com'});
    if (index===1) contacts.push({name:'Shared',email:'EXTRA@example.com'});
    await post('customers',{company:`Bulk QA ${index}`,market:'US',tags:['批次验收'],contacts});
  }
  await page.goto('/mail');
  await page.getByRole('button',{name:'按标签选择收件人'}).click();
  const picker=page.getByRole('dialog',{name:'按标签选择收件人'});
  await picker.getByRole('combobox').click();
  await page.getByRole('option',{name:'批次验收'}).click();
  await expect(picker.getByText(/匹配 53 家客户，可用邮箱 53 个，重复邮箱 1 条，无邮箱客户 1 家/)).toBeVisible();
  for (let index=0; index<3; index++) {
    await picker.getByRole('checkbox',{name:'选择本页'}).check();
    if (index<2) await picker.getByRole('button',{name:'下一页'}).click();
  }
  await expect(picker.getByRole('status')).toHaveText('已选 53 / 100 个收件邮箱');
  await page.screenshot({path:evidence.outputPath('mail-tag-picker-desktop.png'),animations:'disabled'});
  const desktop = page.viewportSize();
  await page.setViewportSize({width:390,height:844});
  await expect(picker.getByRole('button',{name:'应用到草稿'})).toBeInViewport();
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({path:evidence.outputPath('mail-tag-picker-mobile.png'),animations:'disabled'});
  if (desktop) await page.setViewportSize(desktop);
  await picker.getByRole('button',{name:'应用到草稿'}).click();
  await page.getByLabel('主题',{exact:true}).fill('核验批次');
  await page.getByLabel('正文',{exact:true}).fill('Hello');
  await page.getByRole('button',{name:'逐封预览'}).click();
  const preview=page.getByRole('dialog',{name:'确认投递'});
  await expect(preview.getByRole('list',{name:'预览收件人'}).getByRole('listitem')).toHaveCount(53);
  const confirming=page.waitForResponse(r=>r.url().endsWith('/confirm') && r.request().method()==='POST');
  await preview.getByRole('button',{name:'确认发送'}).click();
  const batch=await (await confirming).json();
  expect(batch.deliveries.map((d: {recipient:string}) => d.recipient)).toEqual(
    ['extra@example.com',...Array.from({length:52},(_,i)=>`qa${String(i).padStart(2,'0')}@example.com`)].sort()
  );
  await page.getByRole('dialog',{name:'邮件已入队'}).getByRole('button',{name:'完成'}).click();
  const deliveries = batch.deliveries.slice(0,2);
  execFileSync('uv',['run','--locked','python','-',...deliveries.map((d:{id:string})=>d.id)],{
    cwd:new URL('../../server/',import.meta.url),input:`
import sys
from sqlalchemy import text
from trade_helper_team.database import database
with database().begin() as c:
    for delivery in sys.argv[1:]:
        c.execute(text("UPDATE mail_deliveries SET status='uncertain' WHERE id=:id"), {"id":delivery})
`});
  await page.getByRole('tab',{name:'发件箱'}).click();
  await page.getByRole('combobox',{name:'投递状态'}).click();
  await page.getByText('待核实',{exact:true}).click();
  await page.getByLabel('筛选收件人').fill('extra@example.com');
  await page.getByLabel('筛选收件人').press('Enter');
  const row=page.getByRole('row').filter({hasText:'extra@example.com'});
  await page.getByLabel('计划日期').fill('2000-01-01');
  await expect(row).toHaveCount(0);
  await page.getByLabel('计划日期').fill('');
  await expect(row).toBeVisible();
  await row.getByRole('button').first().click();
  const detail=page.getByRole('dialog',{name:'投递详情'});
  await detail.locator('summary').filter({hasText:'extra@example.com'}).click();
  await detail.getByRole('button',{name:'核实结果'}).click();
  const review=page.getByRole('dialog',{name:'核实投递结果'});
  await review.getByRole('combobox').click();
  await page.getByText('已确认发送',{exact:true}).click();
  await review.getByLabel('核实依据').fill('local provider receipt 01');
  await review.getByRole('button',{name:'保存核实结果'}).click();
  await expect(detail.getByText(/local provider receipt 01/)).toBeVisible();
  const reconcile='mail/deliveries/'+deliveries[0].id+'/reconcile';
  expect((await page.request.post('/api/v1/'+reconcile,{headers,data:{accepted:true,evidence:'local provider receipt 01'}})).status()).toBe(204);
  expect((await page.request.post('/api/v1/'+reconcile,{headers,data:{accepted:false,evidence:'conflict'}})).status()).toBe(409);
  const company=(await (await page.request.get('/api/v1/customers?search=Bulk%20QA%200')).json())[0];
  const history=await (await page.request.get('/api/v1/customers/'+company.id+'/follow-ups')).json();
  expect(history.filter((x:{event_type:string})=>x.event_type==='email_sent')).toHaveLength(1);
  expect((await page.request.post('/api/v1/mail/deliveries/'+deliveries[1].id+'/reconcile',{
    headers,data:{accepted:false,evidence:'local rejection 02'}})).status()).toBe(204);
  const retry=await post('mail/deliveries/'+deliveries[1].id+'/reschedule-preview',{time_zone:'UTC'});
  expect(retry.confirmed_at).toBeNull();
  expect(retry.deliveries[0].status).toBe('preview');
  const content={recipients:[{customer_id:company.id,email:'extra@example.com'}],subject:'older history',body:'hello'};
  for (let index=0; index<26; index++) {
    await post('mail/drafts',{content:{...content,subject:'历史草稿 '+index}});
    const next=await post('mail/previews',content);
    await post('mail/previews/'+next.id+'/confirm',{});
  }
  await page.goto('/mail');
  await page.getByRole('tab',{name:'草稿',exact:true}).click();
  await page.getByRole('button',{name:'下一页',exact:true}).click();
  await expect(page.getByRole('button',{name:'历史草稿 0',exact:true})).toBeVisible();
  await page.getByRole('tab',{name:'发件箱'}).click();
  await page.getByRole('button',{name:'下一页',exact:true}).click();
  await expect(page.getByRole('row').filter({hasText:'另 50 位'})).toBeVisible();
}
