import { Button } from 'antd';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { z } from 'zod';
import { api, resourceSchema } from './api';
import type { Visibility } from './api';

const categoriesSchema = z.array(z.object({ name: z.string(), count: z.number() }));
export type Category = z.infer<typeof categoriesSchema>[number];

export const categoryName = (name: string) => name || '未分类';
export const fileSize = (bytes: number) => `${(bytes / 1024).toLocaleString('zh-CN', { maximumFractionDigits: 1 })} KB`;

export function useResourceCategories(visibility: Visibility) {
  return useQuery({
    queryKey: ['resources', visibility, 'categories'],
    queryFn: async ({ signal }) => categoriesSchema.parse(await api.get('/api/v1/resources/categories', {
      signal, searchParams: { visibility },
    }).json()),
  });
}

export function categoryChoices(categories: readonly Category[], active: string | null) {
  const named = categories.filter(({ name }) => name !== '');
  const choices = [{ name: '', count: categories.find(({ name }) => name === '')?.count ?? 0 }, ...named];
  if (active && !named.some(({ name }) => name === active)) choices.push({ name: active, count: 0 });
  return choices;
}

export function useResourcePage(visibility: Visibility, category: string | null, search: string, page: number) {
  const pageSize = 24;
  return useQuery({
    queryKey: ['resources', visibility, 'files', category, search, page],
    queryFn: async ({ signal }) => {
      const files = z.array(resourceSchema).parse(await api.get('/api/v1/resources', {
        signal, searchParams: {
          visibility, search, limit: pageSize + 1, offset: page * pageSize,
          ...(category === null ? {} : { category }),
        },
      }).json());
      return { items: files.slice(0, pageSize), hasMore: files.length > pageSize };
    },
  });
}

export function useRefreshResources(visibility: Visibility) {
  const cache = useQueryClient();
  return async () => {
    await Promise.all([
      cache.invalidateQueries({ queryKey: ['resources', visibility] }),
      cache.invalidateQueries({ queryKey: ['resource-metadata'] }),
    ]);
  };
}

export function ResourcePager({ page, hasMore, pending, change }: {
  readonly page: number; readonly hasMore: boolean; readonly pending: boolean; readonly change: (page: number) => void;
}) {
  if (page === 0 && !hasMore) return null;
  return <nav className="pager resource-pager" aria-label="资源分页">
    <Button disabled={page === 0 || pending} onClick={() => change(page - 1)}>上一页</Button>
    <span aria-current="page">第 {page + 1} 页</span>
    <Button disabled={!hasMore || pending} onClick={() => change(page + 1)}>下一页</Button>
  </nav>;
}
