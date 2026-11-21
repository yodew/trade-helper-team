import { Check } from "lucide-react";
import type { CustomerId, Page } from "./models";
import { priorityLabel } from "./models";
import { Button, Empty } from "./primitives";

export function CustomerList({
  page,
  selected,
  choose,
}: {
  readonly page: Page;
  readonly selected: CustomerId | null;
  readonly choose: (id: CustomerId) => void;
}) {
  if (!page.customers.length)
    return (
      <Empty>
        <h2>没有符合条件的客户</h2>
        <p>可调整搜索或筛选条件；新客户可先通过插件录入。</p>
      </Empty>
    );
  return (
    <table className="customer-table">
      <caption className="sr-only">客户列表</caption>
      <thead>
        <tr>
          <th scope="col">客户</th>
          <th scope="col" className="product-column">
            国家 / 产品
          </th>
          <th scope="col">下次跟进</th>
          <th scope="col">优先级</th>
        </tr>
      </thead>
      <tbody>
        {page.customers.map((customer) => (
          <tr key={customer.id} className={customer.id === selected ? "selected" : ""}>
            <td>
              <Button
                className="customer-select quiet"
                id={`customer-select-${customer.id}`}
                onClick={() => choose(customer.id)}
                aria-pressed={customer.id === selected}
              >
                <strong>
                  {customer.id === selected && (
                    <Check aria-hidden="true" className="customer-selected-icon" size={16} />
                  )}
                  {customer.name || customer.company || `客户 ${customer.id}`}
                </strong>
                <span>{customer.company || "未填写公司"}</span>
              </Button>
            </td>
            <td className="product-column">
              <span>{customer.country || "未填写"}</span>
              <span className="muted cell-secondary">
                {customer.interested_products || "未填写产品"}
              </span>
            </td>
            <td className="due-cell">{customer.next_follow_up_at || "未安排"}</td>
            <td>
              <span className="priority">{priorityLabel(customer.priority)}</span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
