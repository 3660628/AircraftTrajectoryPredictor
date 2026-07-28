import type { JobStatus } from '../api/types'

const labels: Record<JobStatus, string> = { queued: '排队中', running: '计算中', cancelling: '取消中', succeeded: '已完成', failed: '失败', cancelled: '已取消', interrupted: '已中断' }
export function StatusBadge({ status }: { status: JobStatus }) {
  return <span className={`status status-${status}`}><i />{labels[status]}</span>
}
