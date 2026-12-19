import { expect, test } from '@playwright/test';
import { verifyMailWorkflow } from './mail-acceptance';
import { Buffer } from 'node:buffer';
import { execFileSync } from 'node:child_process';

const baseURL = 'http://localhost:4173';
const password = 'Pass-123';
const pixels = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAGAAAABACAIAAABqVuVZAAABHUlEQVR4nO3boQ3CQBSA4UKwDIFBITEES1jhDII5SFAkzIHAdAU8YQFWYAEmQBzU0Z++A8X/qSbNe+LPpUnF9a63e6X3+i3vZCDmCQIGAgYCBgIGAgYCBgKDqqO03lch9WGTH7bHU2zDbrV8rjpfYhvSfPbbE5SidZrZcJ1mNlwnNtv7/F8sFdTJxotp4YbJaFi4oes58hsEDAQMBAwEDAQMBAwEDAQMBAwEDAQMBAwEDAQMBAwEDAQMBAwEDAQMBAwEDAQMBAwEDAQMBAwEDAQMBAwEDAQMBAwEDAQMBAwEDAQMBAz0vUD16y5BWHOXICxwl6BwQ7cTVBc0yrMljfJsSaPAbIerCP/JbxAwEDAQMBAwEDAQMBAwUNXuAUHdKv8NpvNVAAAAAElFTkSuQmCC', 'base64');

test('administrator and employee use the resource workspace with isolated access', async ({ browser }, evidence) => {
  test.setTimeout(120000);
  const admin = await browser.newPage({ baseURL, viewport: { width: 1440, height: 900 } });
  const employee = await browser.newPage({ baseURL, viewport: { width: 390, height: 844 } });
  const setupToken = process.env['TRADE_HELPER_BROWSER_SETUP_TOKEN'];
  test.skip(!setupToken, 'Requires a fresh migrated test server and administrator setup token');
  if (!setupToken) return;

  await admin.goto('/setup');
  await admin.getByLabel('一次性令牌').fill(setupToken);
  await admin.getByLabel('登录名').fill('owner');
  await admin.getByLabel('显示名称').fill('管理员');
  await admin.getByLabel('新密码').fill(password);
  await admin.getByRole('button', { name: '确认', exact: true }).click();

  await expect(admin.getByRole('heading', { name: '登录工作区' })).toBeVisible();
  await admin.getByLabel('登录名').fill('owner');
  await admin.getByLabel('密码', { exact: true }).fill(password);
  await admin.getByRole('button', { name: '登录', exact: true }).click();
  await expect(admin.getByRole('heading', { name: '员工管理' })).toBeVisible();

  await admin.getByRole('button', { name: '开通员工' }).click();
  const create = admin.getByRole('dialog', { name: '开通员工' });
  await create.getByLabel('姓名').fill('测试员工');
  await create.getByLabel('登录名').fill('worker');
  await create.getByLabel('初始密码').fill(password);
  await create.getByRole('button', { name: '开通', exact: true }).click();
  const employeeRow = admin.getByRole('row', { name: /测试员工/ });
  await expect(create).toBeHidden();
  await expect(employeeRow).toBeVisible();
  await admin.screenshot({ path: evidence.outputPath('employees-1440.png'), animations: 'disabled' });

  await employee.goto('/');
  await employee.getByLabel('登录名').fill('worker');
  await employee.getByLabel('密码', { exact: true }).fill(password);
  await employee.getByRole('button', { name: '登录', exact: true }).click();
  await expect(employee.getByRole('heading', { name: '今日跟进', exact: true })).toBeVisible();
  await expect(employee.getByRole('link', { name: '员工管理' })).toHaveCount(0);

  await employee.bringToFront();
  await employee.getByRole('link', { name: '使用文档' }).click();
  await expect(employee.getByText('员工指南')).toBeVisible();
  await expect(employee.getByRole('button', { name: 'AI 连接与模型' })).toHaveCount(0);
  await employee.getByLabel('搜索使用文档').fill('STARTTLS');
  await expect(employee.getByRole('heading', {name:'配置邮箱与测试收发'})).toBeVisible();
  await employee.getByLabel('搜索使用文档').clear();
  await employee.getByRole('button', {name:'AI 助手写邮件'}).click();
  await employee.reload();
  await expect(employee.getByRole('heading', {name:'AI 助手写邮件'})).toBeVisible();
  expect(await employee.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await employee.screenshot({path:evidence.outputPath('help-390.png'), animations:'disabled', fullPage:true});
  await employee.getByRole('button', {name:'配置邮箱与测试收发'}).click();
  await employee.getByRole('link', {name:'打开「邮箱设置」'}).click();
  await expect(employee.getByRole('tab', {name:'邮箱设置', selected:true})).toBeVisible();
  await employee.getByRole('link', { name: '个人资源' }).click();
  await employee.getByRole('button', { name: '上传资源' }).click();
  const upload = employee.getByRole('dialog', { name: '上传资源' });
  await upload.getByLabel('文件', { exact: true }).setInputFiles({ name: '员工样品.png', mimeType: 'image/png', buffer: pixels });
  await upload.getByLabel('描述', { exact: true }).fill('米白色样品，型号 CT-08');
  await upload.getByRole('button', { name: '保存', exact: true }).click();
  const file = employee.getByRole('link', { name: '下载' });
  await expect(upload).toBeHidden();
  await expect(employee.locator('.ant-modal-wrap:visible')).toHaveCount(0);
  await expect(file).toBeVisible();
  await expect(employee.getByTitle('米白色样品，型号 CT-08', { exact: true })).toBeVisible();
  await employee.getByRole('button', { name: '编辑', exact: true }).click();
  const editResource = employee.getByRole('dialog', { name: '编辑资源' });
  await expect(editResource).toBeVisible();
  await expect(editResource).not.toHaveClass(/ant-zoom-enter/);
  await expect(editResource.getByLabel('描述', { exact: true })).toHaveValue('米白色样品，型号 CT-08');
  await editResource.getByLabel('描述', { exact: true }).fill('确认型号 CT-08');
  await editResource.locator('.ant-modal-footer .ant-btn-primary').click({ timeout: 5_000 });
  await expect(employee.getByTitle('确认型号 CT-08', { exact: true })).toBeVisible();
  const href = await file.getAttribute('href');
  expect(href).toBeTruthy();
  if (!href) throw new Error('Missing download link');
  expect((await admin.request.get(href)).status()).toBe(404);
  expect((await employee.request.get(href)).status()).toBe(200);
  expect((await admin.request.get(`${href}?preview=true`)).status()).toBe(404);
  await employee.getByRole('checkbox', { name: '员工样品.png' }).check();
  await employee.getByRole('button', { name: /批量改分类/ }).click();
  const moveResource = employee.getByRole('dialog', { name: '批量改分类' });
  await moveResource.getByRole('combobox', { name: '目标分类' }).fill('个人样品');
  await moveResource.getByRole('button', { name: '保存分类' }).click();
  await expect(moveResource).toBeHidden();
  const categoryNav = employee.getByRole('navigation', { name: '资源分类' });
  await categoryNav.getByRole('button', { name: /未分类/ }).click();
  await expect(file).toHaveCount(0);
  await categoryNav.getByRole('button', { name: /个人样品/ }).click();
  await expect(file).toHaveAttribute('href', href);
  await expect.poll(() => employee.locator('.resource-cover img').evaluate(
    (element) => element instanceof HTMLImageElement && element.naturalWidth > 0,
  )).toBe(true);
  expect(await employee.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await employee.screenshot({ path: evidence.outputPath('resources-390.png'), animations: 'disabled' });
  await employee.setViewportSize({ width: 1024, height: 900 });
  expect(await employee.evaluate(() => document.documentElement.scrollWidth)).toBe(1024);
  await employee.screenshot({ path: evidence.outputPath('resources-1024.png'), animations: 'disabled' });

  const png = (name: string) => ({ name, mimeType: 'image/png', buffer: pixels });
  await employee.getByRole('button', { name: '上传资源' }).click();
  const libraryFiles = upload.getByLabel('文件', { exact: true });
  await libraryFiles.setInputFiles([png('A.png'), { ...png('bad.png'), buffer: Buffer.from('invalid') }, png('B.png')]);
  await expect(upload.getByLabel('文件名', { exact: true })).toHaveCount(0);
  await upload.getByLabel('描述', { exact: true }).fill('批量样品');
  await upload.getByRole('button', { name: '保存', exact: true }).click();
  await expect(upload.getByText(/bad.png · 请选择 PNG/)).toBeVisible();
  await expect(upload.getByText('本次已上传 2 / 3 个文件')).toBeVisible();
  await upload.getByRole('button', { name: '关闭', exact: true }).last().click();
  await expect(upload).toBeHidden();
  await expect(employee.getByTitle('批量样品', { exact: true })).toHaveCount(2);
  await expect(employee.getByRole('checkbox', { name: 'A.png' })).toBeVisible();
  await expect(employee.getByRole('checkbox', { name: 'B.png' })).toBeVisible();

  await admin.getByRole('button', { name: '开通员工' }).click();
  await create.getByLabel('姓名').fill('接收员工');
  await create.getByLabel('登录名').fill('receiver');
  await create.getByLabel('初始密码').fill(password);
  await create.getByRole('button', { name: '开通', exact: true }).click();
  await expect(create).toBeHidden();
  const receiver = await browser.newPage({ baseURL });
  await receiver.goto('/');
  await receiver.getByLabel('登录名').fill('receiver');
  await receiver.getByLabel('密码', { exact: true }).fill(password);
  await receiver.getByRole('button', { name: '登录', exact: true }).click();
  await expect(receiver.getByRole('heading', { name: '今日跟进', exact: true })).toBeVisible();
  await expect(receiver.getByRole('button', { name: '新增客户' })).toHaveCount(0);
  await employee.getByRole('link', { name: '个人设置' }).click();
  await employee.getByLabel('显示名称').fill('验收显示名');
  await employee.getByRole('button', { name: '保存个人资料' }).click();
  await expect(employee.getByRole('link', { name: '个人设置' })).toHaveText('验收显示名');
  await employee.getByLabel('显示名称').fill('测试员工');
  await employee.getByRole('button', { name: '保存个人资料' }).click();
  await expect(employee.getByRole('link', { name: '个人设置' })).toHaveText('测试员工');
  await employee.getByRole('link', { name: '客户', exact: true }).click();
  await employee.getByRole('button', { name: '新增客户' }).click();
  const customerForm = employee.getByRole('dialog', { name: '新增客户' });
  await customerForm.getByLabel('公司', { exact: true }).fill('华海样品');
  await customerForm.getByLabel('市场', { exact: true }).fill('日本');
  const tagEditor = customerForm.getByRole('combobox', { name: '标签', exact: true });
  await tagEditor.fill('重点采购');
  await tagEditor.press('Enter');
  await customerForm.getByRole('button', { name: '添加联系人' }).click();
  await customerForm.getByLabel('姓名', { exact: true }).fill('采购');
  await customerForm.getByLabel('邮箱', { exact: true }).fill('buyer@example.com');
  await customerForm.getByRole('button', { name: '保存', exact: true }).click();
  await expect(customerForm).toBeHidden();
  await employee.getByRole('button', { name: '华海样品', exact: true }).click();
  const details = employee.getByRole('dialog', { name: '华海样品' });
  await details.getByRole('tab', { name: '跟进', exact: true }).click();
  await details.getByRole('combobox', { name: '事件类型' }).click();
  await employee.getByRole('option', { name: '电话', exact: true }).click();
  await details.getByLabel('跟进内容').fill('已确认样品需求');
  await details.getByRole('button', { name: '记录跟进' }).click();
  await expect(details.getByText('已确认样品需求')).toBeVisible();
  await details.getByLabel('下次跟进', {exact:true}).fill('2035-01-05T10:30');
  const reminderSaved = employee.waitForResponse(response => response.url().endsWith('/reminder') && response.ok());
  await details.getByRole('button',{name:'保存提醒'}).click();
  await reminderSaved;
  await expect(details.getByText('已确认样品需求')).toHaveCount(1);
  await employee.screenshot({path:evidence.outputPath('customer-follow-up-detail.png'),animations:'disabled'});
  await details.getByRole('button', { name: /关闭|close/i }).click();
  await expect(details).toBeHidden();
  await employee.getByRole('link', { name: '今日跟进', exact: true }).click();
  await expect(employee.getByRole('region', { name: '今日跟进记录' }).getByText('已确认样品需求')).toBeVisible();
  await expect(employee.getByRole('region', { name: '今日跟进记录' }).getByText('电话', { exact: true })).toBeVisible();
  await expect(employee.getByRole('button', { name: '新增客户' })).toHaveCount(0);
  await employee.screenshot({ path: evidence.outputPath('employee-follow-up-today.png'), animations: 'disabled' });
  await employee.getByRole('link', { name: '客户', exact: true }).click();
  await expect(employee.getByRole('row', { name: /华海样品/ }).getByText('已确认样品需求')).toBeVisible();

  const origin = '/api/v1/customer-files';
  const sheet = 'Company,Market,Notes\nParallel Co,US,=1+1\n';
  const importUrl = `${origin}/preview?${new URLSearchParams({ filename: 'customers.csv', mapping: JSON.stringify({ company: 0, market: 1, notes: 2 }) })}`;
  const headersFor = async (page: typeof employee) => {
    const cookie = (await page.context().cookies()).find((value) => value.name === '__Host-team-csrf');
    if (!cookie) throw new Error('Missing CSRF cookie');
    return { 'X-CSRF-Token': cookie.value };
  };
  const [originalHeader, receiverHeader] = await Promise.all([headersFor(employee), headersFor(receiver)]);
  const catalogHeaders = await headersFor(admin);
  // Together the two authorized originals exceed 15 MiB. Both AI submission and preview must accept them.
  const largeSample = Buffer.concat([pixels, Buffer.alloc(8 * 1024 * 1024)]);
  const publicSample = await admin.request.post('/api/v1/resources?visibility=public&name=public.png&category=Catalog', {
    data: largeSample, headers: catalogHeaders,
  });
  expect(publicSample.status()).toBe(201);
  for (let start = 0; start < 100; start += 10) {
    const extraFiles = await Promise.all(Array.from({ length: 10 }, (_, index) => admin.request.post(
      `/api/v1/resources?visibility=public&name=Catalog-${start + index}.png&category=Catalog`,
      { data: pixels, headers: catalogHeaders },
    )));
    for (const response of extraFiles) expect(response.status()).toBe(201);
  }
  const privateSample = await receiver.request.post('/api/v1/resources?visibility=private&name=private.png&category=Private', {
    data: largeSample, headers: receiverHeader,
  });
  expect(privateSample.status()).toBe(201);
  await employee.getByRole('button', { name: '导入', exact: true }).click();
  const importer = employee.getByRole('dialog', { name: '导入客户' });
  await expect(importer.getByRole('link', { name: '下载 XLSX 模板' })).toBeVisible();
  const template = await employee.request.get(`${origin}/template?file_format=csv`);
  expect(template.ok()).toBe(true);
  const importFile = Buffer.concat([await template.body(), Buffer.from('导入样品公司,日本,,template@example.com,,,展会客户；采购\n')]);
  await importer.getByLabel('客户表格').setInputFiles({ name: 'template.csv', mimeType: 'text/csv', buffer: importFile });
  await importer.getByRole('button', { name: '预览导入' }).click();
  await expect(importer.getByRole('row', { name: /导入样品公司/ }).getByText('可导入')).toBeVisible();
  await employee.screenshot({ path: evidence.outputPath('customer-import-preview.png'), animations: 'disabled' });
  await importer.getByRole('button', { name: '确认导入可用行' }).click();
  await expect(importer.getByRole('row', { name: /导入样品公司/ }).getByText('已新增')).toBeVisible();
  await importer.getByRole('button', { name: '完成' }).click();
  await expect(employee.getByRole('row', { name: /导入样品公司/ }).getByText('template@example.com')).toBeVisible();
  await expect(employee.getByRole('row', { name: /导入样品公司/ }).getByText('展会客户', { exact: true })).toBeVisible();
  const tagFilter = employee.getByRole('combobox', { name: '按标签筛选' });
  await tagFilter.click();
  await tagFilter.fill('重点');
  await employee.getByRole('option', { name: '重点采购', exact: true }).click();
  await expect(employee.getByRole('row', { name: /华海样品/ }).getByText('重点采购', { exact: true })).toBeVisible();
  await expect(employee.getByRole('row', { name: /导入样品公司/ })).toHaveCount(0);
  const filteredCsv = await (await employee.request.get(`${origin}/export?file_format=csv&tag=重点采购`)).text();
  expect(filteredCsv).toContain('重点采购');
  expect(filteredCsv).not.toContain('导入样品公司');
  await employee.screenshot({ path: evidence.outputPath('customers-tag-filter.png'), animations: 'disabled' });
  const desktop = employee.viewportSize();
  await employee.setViewportSize({ width: 390, height: 844 });
  await expect(tagFilter).toBeVisible();
  await expect.poll(() => employee.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await employee.screenshot({ path: evidence.outputPath('customers-tag-filter-mobile.png'), animations: 'disabled' });
  if (desktop) await employee.setViewportSize(desktop);
  const uploads = await Promise.all([
    employee.request.post(importUrl, { data: sheet, headers: originalHeader }),
    receiver.request.post(importUrl, { data: sheet, headers: receiverHeader }),
  ]);
  for (const result of uploads) expect(result.status()).toBe(201);
  const [first, second] = await Promise.all(uploads.map((item) => item.json()));
  const [a, b] = await Promise.all([
    employee.request.post(`${origin}/${first.id}/confirm`, { headers: originalHeader }),
    receiver.request.post(`${origin}/${second.id}/confirm`, { headers: receiverHeader }),
  ]);
  expect(a.status()).toBe(200);
  expect(b.status()).toBe(200);
  expect([...(await a.json()), ...(await b.json())].map((row) => row.status).sort()).toEqual(['created', 'duplicate']);
  const exp = await Promise.all([
    employee.request.get(`${origin}/export?file_format=csv`),
    receiver.request.get(`${origin}/export?file_format=csv`),
  ]);
  const csv = (await Promise.all(exp.map((file) => file.text()))).filter((content) => content.includes('Parallel Co'));
  expect(csv).toHaveLength(1);
  expect(csv[0]).toContain("'=1+1");

  await admin.getByRole('link', { name: '客户交接' }).click();
  await admin.getByRole('row', { name: /华海样品/ }).getByRole('checkbox').check();
  await admin.getByRole('button', { name: '分配或交接所选客户' }).click();
  const handoff = admin.getByRole('dialog', { name: '确认客户交接' });
  await handoff.getByRole('combobox', { name: '新负责人' }).click();
  await admin.getByText('接收员工 (receiver)', { exact: true }).click();
  await handoff.getByRole('button', { name: '确认交接', exact: true }).click();
  await expect(handoff).toBeHidden();
  await admin.getByRole('button', { name: '华海样品', exact: true }).click();
  await expect(admin.getByText(/测试员工 → 接收员工/)).toBeVisible();
  await admin.getByRole('dialog', { name: '华海样品' }).getByRole('button', { name: /关闭|close/i }).click();
  const workbook = await receiver.request.get(`${origin}/export?file_format=xlsx`);
  expect(workbook.ok()).toBe(true);
  const headers = await receiver.request.post(`${origin}/columns?filename=check.xlsx`, {
    data: await workbook.body(), headers: receiverHeader,
  });
  expect(await headers.json()).toEqual(['公司', '市场', '阶段', '联系人', '邮箱', '电话', '备注', '下次跟进', '标签']);
  await employee.reload();
  await expect(employee.getByRole('button', { name: '华海样品', exact: true })).toHaveCount(0);
  await receiver.getByRole('link', { name: '客户', exact: true }).click();
  await receiver.getByRole('button', { name: '华海样品', exact: true }).click();
  await expect(receiver.getByRole('dialog', { name: '华海样品' }).getByText('重点采购', { exact: true })).toBeVisible();
  await receiver.getByRole('dialog', { name: '华海样品' }).getByRole('tab', {name:'跟进',exact:true}).click();
  await expect(receiver.getByRole('dialog', { name: '华海样品' }).getByText('已确认样品需求', { exact: true })).toBeVisible();

  await receiver.getByRole('dialog', { name: '华海样品' }).getByRole('tab', {name:'邮件',exact:true}).click();
  await expect(receiver.getByRole('dialog', { name: '华海样品' }).getByText('暂无相关邮件')).toBeVisible();
  await receiver.getByRole('dialog', { name: '华海样品' }).getByRole('tab', {name:'资料',exact:true}).click();
  await receiver.getByRole('link', {name:'写邮件',exact:true}).click();
  await expect(receiver.getByText('华海样品 · 采购 <buyer@example.com>', {exact:true})).toBeVisible();
  await receiver.getByRole('button', {name:'新建草稿',exact:true}).click();
  await receiver.getByRole('tab', { name: '邮箱设置' }).click();
  await receiver.getByLabel('邮箱地址').fill('sender@example.com');
  await receiver.getByLabel('发件人名称').fill('样品业务');
  await receiver.getByLabel('邮箱登录名').fill('sender');
  await receiver.getByLabel('邮箱授权码').fill('test-only-password');
  await receiver.getByLabel('SMTP 主机').fill('smtp.example.com');
  await receiver.getByLabel('IMAP 主机').fill('imap.example.com');
  await receiver.getByLabel('邮件签名').fill('Trade Helper 样品组');
  await receiver.getByRole('button', { name: '保存邮箱设置' }).click();
  await expect(receiver.getByText('邮箱设置已保存')).toBeVisible();
  await receiver.route('**/api/v1/mail/mailbox/check/imap', route => route.fulfill({json:{ok:false,stage:'authentication'}}));
  await receiver.getByRole('button',{name:'测试收件'}).click();
  await expect(receiver.getByText('收件失败 · 邮箱鉴权')).toBeVisible();
  await receiver.screenshot({path:evidence.outputPath('mailbox-controls-desktop.png'),animations:'disabled'});
  const mailViewport = receiver.viewportSize();
  await receiver.setViewportSize({width:390,height:844});
  await expect.poll(() => receiver.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await receiver.screenshot({path:evidence.outputPath('mailbox-controls-mobile.png'),animations:'disabled'});
  // A real MIME fixture exercises the parser and private preview routes in the isolated database.
  execFileSync('uv',['run','--locked','python','-'],{
    cwd:new URL('../../server/',import.meta.url),
    input:`
from io import BytesIO
from email.message import EmailMessage
from PIL import Image
from sqlalchemy import text
from trade_helper_team.database import database
from trade_helper_team.inbox_reader import parse_message
from trade_helper_team.inbox_sync import IncomingMailbox,record
with database().connect() as db:
    mailbox=IncomingMailbox.model_validate(db.execute(text("""
        select account_id,address,imap_host,username,encrypted_password,version from mailboxes
        where address='sender@example.com'
    """)).mappings().one())
item=EmailMessage()
item["From"]="Taylor <buyer@example.com>"
item["Subject"]="Sample specifications · AW26"
item.set_content("Original plain version")
item.add_alternative('<html><head><style>.total{color:#983012;font-weight:bold}</style></head><body><h2>Sample request</h2><p>Dear team, please check the materials listed below.</p><table style="width:960px"><tr><th>Article</th><th>Colour</th><th>Quantity</th></tr><tr><td class="total" style="padding:6px;background-color:#eee" background="https://tracking.invalid/bg">CT-08</td><td>Ivory</td><td>100 m</td></tr></table><img src="https://tracking.invalid/pixel"><script>window.top.name="unsafe"</script><p>Regards,<br>Taylor</p></body></html>',subtype="html")
with BytesIO() as out, Image.new("RGB",(480,280),"#f5f7fa") as one,Image.new("RGB",(480,280),"#cbd5e1") as two:
    one.save(out,"PDF",save_all=True,append_images=[two])
    item.add_attachment(out.getvalue(),maintype="application",subtype="pdf",filename="specifications.pdf")
item.add_attachment(b"Sample A,100 m",maintype="text",subtype="plain",filename="notes.csv")
item.add_attachment(b"file",maintype="application",subtype="octet-stream",filename="source.zip")
record(mailbox,100,1,parse_message(item.as_bytes()))
`});
  let externalRequests=0;
  await receiver.route('https://tracking.invalid/**',route=>{
    externalRequests++;
    expect(route.request().headers()['referer']).toBeUndefined();
    return route.fulfill({contentType:'image/png',body:pixels});
  });
  await receiver.getByRole('tab',{name:'收件箱'}).click();
  await receiver.getByRole('button',{name:'Sample specifications · AW26'}).click();
  const incoming = receiver.getByRole('dialog',{name:'Sample specifications · AW26'});
  const frame = receiver.frameLocator('iframe[title="邮件正文"]');
  await expect(frame.getByText('CT-08')).toBeVisible();
  await expect(frame.locator('script,img[src],link,form,[background]')).toHaveCount(0);
  await expect(frame.getByText('CT-08')).toHaveCSS('border-top-width','0px');
  await expect(frame.getByText('CT-08')).toHaveCSS('color','rgb(152, 48, 18)');
  await expect(frame.getByText('CT-08')).toHaveCSS('background-color','rgb(238, 238, 238)');
  await expect(frame.getByText('CT-08')).toHaveCSS('padding-left','6px');
  const pdfThumb = incoming.getByRole('button',{name:'放大 specifications.pdf'});
  await expect.poll(()=>pdfThumb.locator('img').evaluate(img=>(img as HTMLImageElement).naturalWidth)).toBe(128);
  await expect(incoming.getByRole('button',{name:'预览',exact:true})).toHaveCount(2);
  await expect(incoming.getByRole('link',{name:'下载',exact:true})).toHaveCount(3);
  await expect(incoming).not.toHaveClass(/ant-zoom-enter/);
  await expect(incoming.getByText('Taylor',{exact:true})).toBeInViewport();
  await expect.poll(()=>frame.locator('body').evaluate(element=>element.scrollWidth<=document.documentElement.clientWidth)).toBe(true);
  await receiver.screenshot({path:evidence.outputPath('inbox-detail-390.png'),animations:'disabled'});
  expect(await receiver.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await incoming.getByText('纯文本',{exact:true}).click();
  await expect(incoming.getByText('Original plain version')).toBeVisible();
  await incoming.getByText('排版视图',{exact:true}).click();
  if (mailViewport) await receiver.setViewportSize(mailViewport);
  await expect(frame.getByText('CT-08')).toBeVisible();
  await receiver.screenshot({path:evidence.outputPath('inbox-detail.png'),animations:'disabled'});
  expect(externalRequests).toBe(0);
  await incoming.getByRole('button',{name:'显示远程图片'}).click();
  await expect(frame.locator('img[src]')).toHaveCount(1);
  await expect.poll(()=>externalRequests).toBe(2);
  await receiver.keyboard.press('Escape');
  await expect(incoming).toBeHidden();
  await receiver.getByRole('button',{name:'Sample specifications · AW26'}).click();
  await expect(incoming.getByRole('button',{name:'显示远程图片'})).toBeVisible();
  await expect(frame.locator('img[src],[background]')).toHaveCount(0);
  await pdfThumb.click();
  const pdfPreview=receiver.getByRole('dialog',{name:'specifications.pdf'});
  await expect(pdfPreview.getByRole('img')).toBeVisible();
  await pdfPreview.getByRole('button',{name:'下一页'}).click();
  await expect(pdfPreview.getByText('2 / 2')).toBeVisible();
  await receiver.keyboard.press('Escape');
  await expect(pdfPreview).toBeHidden();
  await incoming.getByRole('button',{name:'预览',exact:true}).last().click();
  await expect(receiver.getByText('Sample A,100 m')).toBeVisible();
  await receiver.keyboard.press('Escape');
  await expect(receiver.getByText('Sample A,100 m')).toBeHidden();
  await receiver.keyboard.press('Escape');
  await expect(incoming).toBeHidden();
  expect(externalRequests).toBe(2);
  if (mailViewport) await receiver.setViewportSize(mailViewport);
  await receiver.getByRole('tab', { name: '撰写邮件' }).click();
  const matchesTag = receiver.waitForResponse((response) => {
    const url = new URL(response.url());
    return url.pathname === '/api/v1/customers' && url.searchParams.get('search') === '重点采购' && response.ok();
  });
  await receiver.getByRole('combobox', { name: '客户联系人' }).fill('重点采购');
  await matchesTag;
  await receiver.getByText('华海样品 · 采购 <buyer@example.com>', { exact: true }).click();
  await receiver.getByLabel('主题').fill('样品报价 · {{company}}');
  await receiver.getByLabel('正文').fill('您好，{{contact}}');
  await receiver.getByRole('button', { name: '从资源库选择' }).click();
  const picker = receiver.getByRole('dialog', { name: '从资源库选择附件' });
  await picker.getByRole('combobox', { name: '附件分类' }).click();
  await receiver.getByRole('option', { name: /Catalog/ }).click();
  await picker.getByRole('button', { name: '下一页' }).click();
  await expect(picker.getByText('第 2 页')).toBeVisible();
  await picker.getByRole('searchbox', { name: '搜索附件' }).fill('public');
  await picker.getByRole('searchbox', { name: '搜索附件' }).press('Enter');
  const thumb = (name: string) => receiver.getByRole('button', {name:'放大 '+name,exact:true});
  await expect(thumb('public.png').locator('img')).toHaveJSProperty('naturalWidth',96);
  await thumb('public.png').click();
  const photo = receiver.getByRole('dialog',{name:'public.png'});
  await expect(photo.getByRole('img')).toBeVisible();
  await receiver.keyboard.press('Escape');
  await expect(photo).toBeHidden();
  await expect(picker.getByRole('checkbox',{name:'public.png'})).not.toBeChecked();
  await picker.getByRole('checkbox', { name: 'public.png' }).check();
  await picker.getByText('个人资源', { exact: true }).click();
  await picker.getByRole('searchbox', { name: '搜索附件' }).fill('private');
  await picker.getByRole('searchbox', { name: '搜索附件' }).press('Enter');
  await picker.getByRole('checkbox', { name: 'private.png' }).check();
  await expect(picker.getByRole('status')).toHaveText('已选 2 / 12 个附件');
  await expect(picker.getByText(/附件总大小/)).toBeVisible();
  await receiver.screenshot({ path: evidence.outputPath('resource-attachment-picker.png'), animations: 'disabled' });
  await picker.getByRole('button', { name: '确认选择' }).click();
  await expect(receiver.getByRole('button', { name: '移除 public.png' })).toBeVisible();
  await expect(receiver.getByRole('button', { name: '移除 private.png' })).toBeVisible();
  await expect(picker).toBeHidden();
  await expect(thumb('private.png').locator('img')).toHaveJSProperty('naturalWidth',96);
  const attempts: string[] = [];
  const uploadUrl = /\/api\/v1\/resources\?/;
  await receiver.route(uploadUrl, async route => {
    if (route.request().method() === 'POST') {
      const name = new URL(route.request().url()).searchParams.get('name')!;
      attempts.push(name);
      if (name === 'retry.png' && attempts.length === 2) return route.fulfill({status:507});
    }
    return route.continue();
  });
  const localFiles = receiver.getByLabel('本地上传附件');
  await localFiles.setInputFiles(Array.from({length:11}, (_,i) => png(i+'.png')));
  await expect(receiver.getByText(/还可添加 10 个。本次未上传/)).toBeVisible();
  await localFiles.setInputFiles([png('local.png'), png('retry.png'), png('next.png')]);
  await expect(receiver.getByText(/retry.png · 数据卷空间不足/)).toBeVisible();
  await expect(receiver.getByRole('button',{name:'逐封预览'})).toBeDisabled();
  await expect(thumb('local.png').locator('img')).toHaveJSProperty('naturalWidth',96);
  await expect(thumb('next.png')).toBeVisible();
  await receiver.getByRole('button',{name:'仅重试失败项'}).click();
  await expect(thumb('retry.png')).toBeVisible();
  expect(attempts).toEqual(['local.png','retry.png','next.png','retry.png']);
  await receiver.unroute(uploadUrl);
  for (const name of ['retry.png','next.png']) await receiver.getByRole('button',{name:'移除 '+name}).click();
  await receiver.getByRole('button',{name:'AI 助手',exact:true}).click();
  const ai = receiver.getByRole('dialog',{name:'AI 邮件草稿'});
  await expect(ai.locator('.attachment-thumb img')).toHaveCount(3);
  await ai.getByLabel('本地上传附件').setInputFiles([png('AI-1.png'), png('AI-2.png')]);
  await expect(ai.locator('.attachment-thumb img')).toHaveCount(5);
  for (const name of ['AI-1.png','AI-2.png']) await ai.getByRole('button',{name:'移除 '+name}).click();
  await expect(ai.locator('.attachment-thumb img')).toHaveCount(3);
  await expect(ai.locator('.attachment-thumb img').first()).toHaveJSProperty('naturalWidth',96);
  await expect(ai).not.toHaveClass(/ant-zoom-enter/);
  await ai.screenshot({path:evidence.outputPath('assistant-attachments.png'),animations:'disabled'});
  await ai.getByRole('button',{name:'放大 public.png'}).click();
  await expect(photo.getByRole('img')).toBeVisible();
  await receiver.keyboard.press('Escape');
  await expect(photo).toBeHidden();
  const mailSubmission = receiver.waitForResponse(r => r.url().endsWith('/api/v1/assistant/drafts'));
  await ai.getByRole('button',{name:'运行助手'}).click();
  const mailJob = await (await mailSubmission).json();
  await expect(ai.getByText('实时推送')).toBeVisible();
  updateResearch(mailJob.id, 'mail');
  await expect(ai.getByText('Hello from the live preview')).toBeVisible();
  await expect(ai.getByText(/已准备附件/)).toBeVisible();
  await ai.screenshot({path:evidence.outputPath('mail-console.png'),animations:'disabled'});
  await receiver.keyboard.press('Escape');
  await expect(ai).toBeHidden();
  await receiver.route('**/assistant/jobs/*/events', route => route.abort());
  await receiver.getByRole('button',{name:'AI 助手',exact:true}).click();
  await expect(ai.getByText(/定时查询中/)).toBeVisible();
  await expect(ai.getByText('Hello from the live preview')).toBeVisible();
  await ai.getByRole('button',{name:'取消任务'}).click();
  await expect(ai.getByRole('status')).toHaveText('已取消');
  await expect(ai.getByText('Hello from the live preview')).toBeHidden();
  await receiver.unroute('**/assistant/jobs/*/events');
  await receiver.keyboard.press('Escape');
  await expect(ai).toBeHidden();
  await receiver.getByRole('button',{name:'移除 local.png'}).click();
  await receiver.getByLabel('预约发送时间').fill('2035-01-02T14:30');
  await receiver.getByRole('button', { name: '保存草稿' }).click();
  await expect(receiver.getByText('草稿已保存')).toBeVisible();
  expect((await admin.request.patch('/api/v1/resources/categories', {
    data: { visibility: 'public', ids: [(await publicSample.json()).id], category: 'Updated' },
    headers: catalogHeaders,
  })).status()).toBe(204);
  await receiver.getByRole('tab', { name: '草稿', exact: true }).click();
  await expect(receiver.locator('.attachment-strip img').first()).toHaveJSProperty('naturalWidth',96);
  await receiver.getByRole('button', { name: '样品报价 · {{company}}' }).click();
  await expect(receiver.getByRole('button', { name: '移除 public.png' })).toBeVisible();
  await receiver.getByRole('button', { name: '逐封预览' }).click();
  const preview = receiver.getByRole('dialog', { name: '确认投递' });
  await preview.getByText('buyer@example.com', { exact: true }).click();
  await expect(preview.getByText('样品报价 · 华海样品')).toBeVisible();
  await expect(preview.getByText(/Trade Helper 样品组/)).toBeVisible();
  await receiver.screenshot({ path: evidence.outputPath('mail-preview-signature.png'), animations: 'disabled' });
  await expect(preview.locator('.attachment-thumb img').first()).toHaveJSProperty('naturalWidth',96);
  await expect(preview.getByText(/public.png/)).toBeVisible();
  await expect(preview.getByText(/private.png/)).toBeVisible();
  await preview.getByRole('button', { name: '确认发送' }).click();
  const queued = receiver.getByRole('dialog', { name: '邮件已入队' });
  await expect(queued.getByText('已排队')).toBeVisible();
  await queued.getByRole('button', { name: '完成' }).click();
  await receiver.getByRole('tab', { name: '发件箱' }).click();
  await expect(receiver.getByRole('row', { name: /2035/ }).getByText('buyer@example.com')).toBeVisible();
  await receiver.screenshot({ path: evidence.outputPath('employee-outbox.png'), animations: 'disabled' });
  await receiver.getByRole('button', { name: /2035/ }).click();
  const outboxDetail = receiver.getByRole('dialog',{name:'投递详情'});
  await outboxDetail.locator('details.mail-preview summary').first().click();
  await expect(outboxDetail.locator('details.mail-preview .attachment-thumb img').first()).toHaveJSProperty('naturalWidth',96);
  await receiver.getByRole('button', { name: '取消本批未发送邮件' }).click();
  await expect(receiver.getByText('已取消')).toBeVisible();

  await admin.getByRole('link', {name:'公共资源',exact:true}).click();
  await admin.getByRole('button', {name:'上传资源'}).click();
  const publicUpload = admin.getByRole('dialog',{name:'上传资源'});
  await publicUpload.getByLabel('文件',{exact:true}).setInputFiles([png('public-a.png'), png('public-b.png')]);
  await publicUpload.getByRole('button',{name:'保存',exact:true}).click();
  await expect(publicUpload).toBeHidden();
  await expect(admin.getByText(/已上传 2 个资源/)).toBeVisible();
  await admin.getByRole('navigation', {name:'资源分类'}).getByRole('button',{name:/未分类/}).click();
  await expect(admin.getByRole('checkbox',{name:'public-a.png'})).toBeVisible();
  await expect(admin.getByRole('checkbox',{name:'public-b.png'})).toBeVisible();
  await admin.getByRole('button',{name:'替换',exact:true}).first().click();
  const replace = admin.getByRole('dialog',{name:'替换资源'});
  await expect(replace.getByLabel('文件',{exact:true})).toHaveJSProperty('multiple', false);
  await replace.getByRole('button',{name:'取消',exact:true}).click();

  await admin.getByRole('link', { name: '员工管理' }).click();
  await employeeRow.getByRole('button', { name: '停用', exact: true }).click();
  await admin.getByRole('button', { name: '确定', exact: true }).click();
  await expect(employeeRow.getByText('已停用')).toBeVisible();
  await employee.reload();
  await expect(employee.getByRole('heading', { name: '登录工作区' })).toBeVisible();
  await admin.getByRole('link', {name:'使用文档'}).click();
  await expect(admin.getByText('管理员指南')).toBeVisible();
  await admin.getByRole('button', {name:'AI 连接与模型'}).click();
  await expect(admin.getByRole('link', {name:'打开「AI 连接」'})).toBeVisible();
  await admin.screenshot({path:evidence.outputPath('help-1440.png'), animations:'disabled'});
  await admin.getByRole('link', { name: '系统状态' }).click();
  await expect(admin.getByRole('heading', {name:'外部访问地址'})).toBeVisible();
  await expect(admin.getByRole('heading', { name: '系统状态' })).toBeVisible();
  await expect(admin.getByText('未配置外部访问地址')).toBeVisible();
  await expect(admin.getByText(/^团队版 v\d+\.\d+\.\d+$/)).toBeVisible();
  await admin.route('**/api/v1/system', async route => {
    const response = await route.fetch();
    await route.fulfill({response, json:{...await response.json(), external_login_url:'https://team.example:8443/login'}});
  });
  await admin.getByRole('button', {name:'刷新', exact:true}).click();
  await expect(admin.getByRole('link', {name:'https://team.example:8443/login'}))
    .toHaveAttribute('href','https://team.example:8443/login');
  await admin.unroute('**/api/v1/system');
  let bound = '192.168.5.10';
  const current = '192.168.7.12';
  const proposed = 'https://' + current + ':8443/login';
  const lanStatus = () => ({bound_ip:bound,current_ip:current,interface:'en0',proposed_url:proposed,notice:null});
  await admin.route('**/api/v1/system', async route => {
    const response = await route.fetch();
    await route.fulfill({response, json:{...await response.json(), lan:lanStatus(),
      external_login_url:'https://' + bound + ':8443/login'}});
  });
  await admin.route('**/api/v1/system/refresh-access', async route => {
    expect(route.request().method()).toBe('POST');
    expect(route.request().postDataJSON()).toEqual({bound_ip:bound,current_ip:current});
    bound = current;
    await route.fulfill({json:lanStatus()});
  });
  await admin.getByRole('button', {name:'刷新',exact:true}).click();
  const accessPanel = admin.getByRole('region',{name:'外部访问地址'});
  await expect(accessPanel.getByText('检测到局域网地址变化')).toBeVisible();
  await expect(accessPanel.getByRole('link',{name:/192.168.5.10/})).toHaveCount(0);
  await admin.setViewportSize({width:390,height:844});
  await accessPanel.screenshot({path:evidence.outputPath('lan-change.png'),animations:'disabled'});
  await accessPanel.getByRole('button',{name:'刷新访问地址'}).click();
  const confirmLan = admin.getByRole('dialog',{name:'确认刷新访问地址'});
  await expect(confirmLan.getByText(proposed)).toBeVisible();
  await confirmLan.getByRole('button',{name:/取.*消/}).click();
  await expect(confirmLan).toBeHidden();
  expect(bound).toBe('192.168.5.10');
  await accessPanel.getByRole('button',{name:'刷新访问地址'}).click();
  await confirmLan.getByRole('button',{name:'确认刷新'}).click();
  await expect(accessPanel.getByRole('link',{name:proposed})).toHaveAttribute('href',proposed);
  await expect(accessPanel.getByText(/已通过本机 HTTPS/)).toBeVisible();
  await admin.setViewportSize({width:1440,height:900});
  await accessPanel.screenshot({path:evidence.outputPath('lan-ready.png'),animations:'disabled'});
  await admin.unroute('**/api/v1/system/refresh-access');
  await admin.unroute('**/api/v1/system');
  const navigation = admin.getByRole('navigation', { name: '工作区' });
  expect((await navigation.getByRole('link').allTextContents()).slice(-2)).toEqual(['系统状态', 'AI 连接']);
  await expect(admin.getByRole('region', { name: 'Codex App Server' })).toHaveCount(0);
  await admin.getByRole('link', { name: 'AI 连接', exact: true }).click();
  const guide = admin.getByRole('region', { name: 'Codex App Server' });
  await expect(admin.getByText('App Server 默认模型')).toBeVisible();
  let override: string | null = null;
  let effort: string | null = null;
  const baseline = {id:'qa-default', label:'QA default', images:true, efforts:['low','high'], default_effort:'low'};
  const models = [baseline];
  await admin.route('**/api/v1/assistant/connection', route => route.fulfill({ json: {
    endpoint:'ws://127.0.0.1:19821', model:override ?? 'qa-default', override, effort, deployment_model:null,
    catalog:{default:'qa-default', configured_effort:'high', models},
  }}));
  await admin.route('**/api/v1/assistant/connection/model', route => {
    ({model:override, effort} = route.request().postDataJSON());
    return route.fulfill({status:204});
  });
  const refreshModels = admin.getByRole('button', {name:'刷新模型'});
  const chooseModel = admin.locator('.model-controls .ant-select').first();
  const chooseEffort = admin.locator('.model-controls .ant-select').last();
  const saveSettings = admin.getByRole('button', {name:'保存设置'});
  const currentChoice = admin.locator('.ai-provider strong');
  await refreshModels.click();
  await expect(currentChoice.first()).toHaveText('qa-default');
  await expect(currentChoice.last()).toHaveText('高 · High');
  await expect(admin.getByText(/1 个可用模型/)).toBeVisible();
  const added = {...baseline,id:'qa-model',label:'QA model',efforts:['low','high','ultra']};
  models.push(added);
  await refreshModels.click();
  await expect(admin.getByText(/2 个可用模型/)).toBeVisible();
  await chooseModel.click();
  await admin.getByText('QA model', {exact:true}).last().click();
  await chooseEffort.click();
  await admin.getByText('极限 · Ultra', {exact:true}).last().click();
  await saveSettings.click();
  await expect(currentChoice.first()).toHaveText('qa-model');
  await expect(currentChoice.last()).toHaveText('极限 · Ultra');
  expect(effort).toBe('ultra');
  await admin.setViewportSize({width:1024, height:800});
  await admin.locator('.ai-provider').screenshot({path:evidence.outputPath('reasoning-1024.png'), animations:'disabled'});
  await admin.setViewportSize({width:1440, height:900});
  added.efforts = ['low'];
  await refreshModels.click();
  await expect(admin.getByText(/不再提供所选档位/)).toBeVisible();
  await expect(saveSettings).toBeDisabled();
  models.pop();
  await refreshModels.click();
  await expect(admin.getByText(/当前模型未出现在/)).toBeVisible();
  await chooseModel.click();
  await admin.getByText('跟随默认设置 · qa-default', {exact:true}).last().click();
  await expect(chooseEffort).toContainText('跟随默认 · 高 · High');
  await saveSettings.click();
  await expect(currentChoice.first()).toHaveText('qa-default');
  expect(effort).toBeNull();
  await chooseEffort.click();
  await admin.getByText('低 · Low', {exact:true}).last().click();
  await saveSettings.click();
  await expect(currentChoice.last()).toHaveText('低 · Low');
  expect(override).toBeNull();
  expect(effort).toBe('low');
  await chooseEffort.click();
  await admin.getByText('跟随默认 · 高 · High', {exact:true}).last().click();
  await saveSettings.click();
  await expect(currentChoice.last()).toHaveText('高 · High');
  expect(effort).toBeNull();
  await guide.getByRole('button', { name: '启动 Codex App Server' }).click();
  await expect(guide.getByText(/start-codex-app-server.sh ws:/)).toBeVisible();
  await guide.getByRole('button', { name: '测试连接' }).click();
  await expect(guide.getByText(/等待助手进程领取/)).toBeVisible();
  await guide.getByRole('button', { name: '取消测试' }).click();
  await expect(guide.getByText('测试已取消。')).toBeVisible();
  await admin.screenshot({ path: evidence.outputPath('codex-guide.png'), animations: 'disabled' });
  await admin.setViewportSize({ width: 390, height: 844 });
  expect(await guide.evaluate((element) => element.scrollWidth)).toBeLessThanOrEqual(358);
  expect(await admin.locator('.ai-provider').evaluate(element => element.scrollWidth)).toBeLessThanOrEqual(358);
  await admin.locator('.ai-provider').screenshot({path:evidence.outputPath('reasoning-390.png'), animations:'disabled'});
  await admin.screenshot({ path: evidence.outputPath('codex-guide-390.png'), animations: 'disabled' });
  await admin.setViewportSize({ width: 1440, height: 900 });
  await admin.getByRole('link', { name: '系统状态', exact: true }).click();
  await expect(admin.getByText('数据卷', { exact: true })).toBeVisible();
  await admin.getByRole('link', { name: '潜客研究' }).click();
  const leads = '/api/v1/assistant/leads';
  const adminHeaders = await headersFor(admin);
  const criteria = { product: 'Sample fabric', market: 'Japan', customer_type: 'Importer', freshness_months: 12, limit: 10 };
  for (let index = 0; index < 10; index += 1) {
    const task = await admin.request.post(leads, {
      headers: adminHeaders, data: { ...criteria, product: `Prior research ${index + 1}` },
    });
    expect(task.status()).toBe(202);
    const job = await task.json();
    expect((await admin.request.post(`/api/v1/assistant/jobs/${job.id}/cancel`, { headers: adminHeaders })).status()).toBe(204);
  }
  await admin.getByRole('button', { name: '新建研究任务' }).click();
  const editor = admin.getByRole('dialog', { name: '新建研究任务' });
  await editor.getByLabel('产品', { exact: true }).fill(criteria.product);
  await editor.getByLabel('市场', { exact: true }).fill(criteria.market);
  await editor.getByLabel('客户类型', { exact: true }).fill(criteria.customer_type);
  const request = admin.waitForResponse((response) => response.url().endsWith(leads) && response.request().method() === 'POST');
  await editor.getByRole('button', { name: '让助手搜索' }).click();
  const job = await (await request).json();
  const leadDetails = admin.getByRole('dialog', { name: '任务执行详情' });
  await expect(leadDetails.getByText('等待助手领取任务。')).toBeVisible();

  await expect(leadDetails.getByText('实时推送')).toBeVisible();
  updateResearch(job.id, 'running');
  await expect(leadDetails.getByRole('status')).toHaveText('执行中');
  await expect(leadDetails.getByText('Japan fabric importers')).toBeVisible();
  await expect(leadDetails.getByText('检索 1 次 · 查阅 1 个网站')).toBeVisible();
  await admin.setViewportSize({ width: 390, height: 844 });
  await leadDetails.screenshot({path:evidence.outputPath('lead-console-390.png'),animations:'disabled'});
  await admin.setViewportSize({ width: 1440, height: 900 });
  await admin.screenshot({ path: evidence.outputPath('lead-progress-1440.png'), animations: 'disabled' });
  updateResearch(job.id, 'quiet');
  await expect(leadDetails.getByText(/正在等待新的 AI 输出/)).toBeVisible();
  updateResearch(job.id, 'stale');
  await expect(leadDetails.getByText(/进程心跳延迟/)).toBeVisible();
  await expect(leadDetails.getByText(/正在等待新的 AI 输出/)).toBeHidden();
  updateResearch(job.id, 'succeeded');

  const candidates = admin.getByRole('dialog', { name: '候选公司' });
  await expect(candidates).toBeVisible();
  await candidates.getByText('执行记录',{exact:true}).click();
  await expect(candidates.getByText('Japan fabric importers')).toBeVisible();
  await candidates.getByText('执行记录',{exact:true}).click();
  const candidate = candidates.getByRole('row', { name: /A Textile Company/ });
  await expect(candidate.getByText('a@textile.example')).toBeVisible();
  await expect(candidate.getByText('已核验', { exact: true })).toBeVisible();
  await expect(candidate.getByText('未审核', { exact: true })).toBeVisible();
  await candidates.getByRole('button', { name: '下一页' }).click();
  await expect(candidates.getByText('F Textile Company')).toBeVisible();
  await candidates.getByRole('button', { name: '上一页' }).click();
  const reviewResponse = admin.waitForResponse(r => r.url().endsWith('/review') && r.request().method() === 'POST');
  await candidate.getByRole('button', { name: '审核并录入' }).click();
  expect(await (await reviewResponse).json()).toMatchObject({status:'recorded',details:{company:'A Textile Company'}});
  await expect(candidate.getByText('已录入')).toBeVisible();
  await admin.screenshot({ path: evidence.outputPath('lead-results-1440.png'), animations: 'disabled' });
  await admin.setViewportSize({ width: 390, height: 844 });
  expect(await candidates.evaluate((element) => element.getBoundingClientRect().width)).toBeLessThanOrEqual(390);
  await admin.screenshot({ path: evidence.outputPath('lead-results-390.png'), animations: 'disabled' });
  const mobileReview = candidates.getByRole('button', { name: '审核并录入' }).first();
  await mobileReview.scrollIntoViewIfNeeded();
  await expect(mobileReview).toBeInViewport();
  await candidates.getByRole('button', { name: /关闭|close/i }).click();

  await admin.setViewportSize({ width: 1440, height: 900 });
  await expect(admin.getByRole('row').nth(1).getByText(/Sample fabric/)).toBeVisible();
  await admin.getByRole('button', { name: /Sample fabric · Japan · Importer/ }).click();
  const demand = admin.getByRole('dialog', { name: '研究需求' });
  await expect(demand.getByText('最近 12 个月')).toBeVisible();
  await demand.getByRole('button', { name: /关闭|close/i }).click();
  await expect(demand).toBeHidden();
  await admin.screenshot({ path: evidence.outputPath('lead-jobs-1440.png'), animations: 'disabled' });
  await admin.getByRole('button', { name: '下一页' }).click();
  await expect(admin.getByText('第 2 页')).toBeVisible();
  await expect(admin.getByRole('button', { name: /Prior research 1 ·/ })).toBeVisible();

  await admin.getByRole('link', { name: '客户交接' }).click();
  const unassigned = admin.getByRole('row', { name: /A Textile Company/ });
  await expect(unassigned.getByText('无', { exact: true })).toBeVisible();
  await expect(unassigned.getByText('a@textile.example')).toBeVisible();
  await expect(await receiver.request.get('/api/v1/customers?search=A+Textile+Company').then((response) => response.json())).toEqual([]);
  await unassigned.getByRole('button', { name: '分配', exact: true }).click();
  const assign = admin.getByRole('dialog', { name: '分配客户' });
  await assign.getByRole('combobox', { name: '新负责人' }).click();
  await admin.getByText('接收员工 (receiver)', { exact: true }).click();
  await assign.getByRole('button', { name: '确认分配' }).click();
  await expect(assign).toBeHidden();
  await expect(unassigned.getByText('接收员工', { exact: true })).toBeVisible();
  await admin.screenshot({ path: evidence.outputPath('customer-assignment-1440.png'), animations: 'disabled' });
  await receiver.goto('/customers');
  const assigned = receiver.getByRole('row', { name: /A Textile Company/ });
  await expect(assigned.getByText('a@textile.example')).toBeVisible();
  await receiver.screenshot({ path: evidence.outputPath('employee-contacts.png'), animations: 'disabled' });

  await verifyMailWorkflow(receiver, receiverHeader, evidence);

  await admin.getByRole('button', { name: '退出登录' }).click();
  await expect(admin).toHaveURL(/\/login$/, { timeout: 2000 });
  await expect(admin.getByRole('heading', { name: '登录工作区' })).toBeVisible();
  await admin.screenshot({ path: evidence.outputPath('signed-out-390.png'), animations: 'disabled' });
  await admin.goto('/leads');
  await expect(admin).toHaveURL(/\/login$/);
});


function updateResearch(id: string, step: 'running' | 'succeeded' | 'mail' | 'quiet' | 'stale') {
  execFileSync('uv', ['run', '--locked', 'python', '-', id, step], {
    cwd: new URL('../../server/', import.meta.url),
    input: `
import json
import sys
from datetime import UTC, datetime
from uuid import UUID
from sqlalchemy import text
from trade_helper_team.assistant_models import DraftPreview, ProgressEvent
from trade_helper_team.operations import heartbeat
from trade_helper_team.assistant_worker import Work, record_progress, save_result
from trade_helper_team.codex_rpc import RunResult
from trade_helper_team.database import database

job_id = UUID(sys.argv[1])
if sys.argv[2] in ("running", "mail"):
    with database().begin() as connection:
        connection.execute(text("UPDATE assistant_jobs SET status='running' WHERE id=:id"), {"id": job_id})
        heartbeat(connection, "assistant")
    def step(kind, detail=None):
        record_progress(job_id, ProgressEvent(kind=kind, at=datetime.now(UTC), detail=detail))
    if sys.argv[2] == "mail":
        step("preparing")
        step("attachments_ready", "3")
        step("connecting")
        step("started")
        record_progress(job_id, ProgressEvent(kind="writing",at=datetime.now(UTC)), 62,
                        DraftPreview(subject="Product samples",body="Hello from the live preview"))
    else:
        step("connecting")
        step("started")
        step("search_started")
        step("search_completed", "Japan fabric importers")
        step("page_completed", "textile.example")
elif sys.argv[2] in ("quiet", "stale"):
    with database().begin() as connection:
        if sys.argv[2] == "stale":
            connection.execute(text("UPDATE worker_health SET last_seen=now()-interval '3 minutes' WHERE name='assistant'"))
        connection.execute(text("UPDATE assistant_jobs SET activity=activity || jsonb_build_object('ai_at',now()-interval '45 seconds') WHERE id=:id"), {"id":job_id})
else:
    with database().connect() as connection:
        work = Work.model_validate(connection.execute(
            text("SELECT id,account_id,kind,payload FROM assistant_jobs WHERE id=:id"),
            {"id": job_id},
        ).mappings().one())
    output = {"candidates": [
        {"company": f"{letter} Textile Company", "market": "Japan", "relevance": "Fabric importer", "contact": "",
         "email": f"{letter.lower()}@textile.example", "verified": letter == "A",
         "evidence": [{"url": "https://example.com/", "explanation": "Industry directory", "checked_at": "2025-01-01"}]}
        for letter in "ABCDEF"
    ]}
    save_result(work, RunResult(json.dumps(output), "thread-test", "turn-test", True))
`,
  });
}
