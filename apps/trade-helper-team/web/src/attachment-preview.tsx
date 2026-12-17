import { useState } from 'react';
import { Alert, Button, Modal, Space, Spin } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { z } from 'zod';
import { api, status } from './api';


const previewResult = z.union([
  z.object({pages:z.literal(1),text:z.string()}),
  z.object({pages:z.number().int().positive(),jpeg:z.string()}),
]);

type PreviewFile = {
  name: string;
  url: string;
  download?: string;
};

function AttachmentPreview({name,url,download,close}:PreviewFile & {close:()=>void}) {
  const [page,setPage] = useState(1);
  const preview = useQuery({
    queryKey:['attachment-preview',url,page],retry:false,gcTime:0,refetchOnWindowFocus:false,
    queryFn:async ({signal}) => previewResult.parse(await api.get(url,{searchParams:{page}, signal}).json()),
  });
  const data = preview.data;
  return <Modal title={name} width={880} onCancel={close} open className="workspace-detail inbox-preview"
    footer={<div className="inbox-preview-actions">
      {data && data.pages > 1 && <Space>
        <Button disabled={page===1} onClick={()=>setPage(page-1)}>上一页</Button>
        <span>{page} / {data.pages}</span>
        <Button disabled={page===data.pages} onClick={()=>setPage(page+1)}>下一页</Button>
      </Space>}
      {download && <a href={download} download>下载原件</a>}
    </div>}>
    {preview.isPending && <Spin tip="正在生成预览"><div style={{height:160}} /></Spin>}
    {preview.isError && <Alert type="warning" showIcon message={status(preview.error,404)
      ? '附件已不可用' : '暂时无法预览此文件。'} />}
    {data && <div key={page} className="inbox-preview-content">
      {'text' in data ? <pre>{data.text}</pre> : <img src={'data:image/jpeg;base64,'+data.jpeg} alt={name}/>}
    </div>}
  </Modal>;
}

export function AttachmentPreviewButton({inbox = false, ...file}: PreviewFile & {inbox?: boolean}) {
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState<string>();
  const visual = !inbox || /\.(png|jpe?g|webp|gif|pdf)$/i.test(file.name);
  if (!visual && !/\.(txt|csv)$/i.test(file.name)) return null;
  const label = file.name.match(/\.([a-z0-9]{1,4})$/i)?.[1]?.toUpperCase() ?? '文件';
  return <>
    {visual && <button type="button" className="attachment-thumb" aria-label={'放大 ' + file.name}
      title={file.name} onClick={() => setOpen(true)}>
      {failed === file.url ? label : <img src={file.url + '?thumbnail=true'} alt="" loading="lazy"
        decoding="async" onError={() => setFailed(file.url)} />}
    </button>}
    {inbox && <Button type="link" size="small" onClick={() => setOpen(true)}>预览</Button>}
    {open && <AttachmentPreview key={file.url} {...file} close={() => setOpen(false)} />}
  </>;
}

export function ResourceThumb({file}: {file: {id: string; name: string}}) {
  const path = '/api/v1/resources/' + file.id;
  return <AttachmentPreviewButton name={file.name} url={path+'/preview'} download={path+'/file'} />;
}
