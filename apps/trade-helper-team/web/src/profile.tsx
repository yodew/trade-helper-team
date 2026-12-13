import { Alert, Button, Form, Input } from 'antd';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { accountSchema, api, errorText, type Account } from './api';

export function Profile({account}: {readonly account: Account}) {
  const cache = useQueryClient();
  const save = useMutation({
    mutationFn: async (data: {display_name: string}) => accountSchema.parse(await api.put('/api/v1/auth/me', {json:data}).json()),
    onSuccess: updated => cache.setQueryData(['identity'], updated),
  });
  return <>
    <div className="page-heading"><h1>个人设置</h1></div>
    <section className="mail-panel">
      {save.isError && <Alert type="error" message={errorText(save.error)} />}
      {save.isSuccess && <Alert type="success" message="个人资料已保存" />}
      <Form layout="vertical" initialValues={account} onFinish={(fields: {display_name: string}) => save.mutate(fields)}>
        <Form.Item label="登录名"><Input value={account.login_name} readOnly /></Form.Item>
        <Form.Item label="显示名称" name="display_name" rules={[{required:true,whitespace:true,max:150}]}>
          <Input maxLength={150} />
        </Form.Item>
        <Button htmlType="submit" type="primary" loading={save.isPending}>保存个人资料</Button>
      </Form>
    </section>
  </>;
}
