import { zodResolver } from '@hookform/resolvers/zod'
import { useForm } from 'react-hook-form'
import { z } from 'zod'
import type { SimulationRequest } from '../api/types'

const schema = z.object({
  vehicle_family: z.enum(['commercial','fixed-wing-uas','multirotor-uas']),
  route: z.string(), aircraft: z.string().min(2).max(8),
  flight_level: z.coerce.number().min(50).max(510), cruise_mach: z.coerce.number().min(0.3).max(0.95),
  mass_kg: z.coerce.number().positive(), time_step_seconds: z.coerce.number().min(0.1).max(60),
}).superRefine((value,ctx)=>{if(value.vehicle_family==='commercial'&&value.route.length<8)ctx.addIssue({code:'custom',path:['route'],message:'请输入有效航路'})})
type Fields=z.input<typeof schema>;type Output=z.output<typeof schema>

export function SimulationForm({ defaults,disabled,onSubmit }:{defaults:SimulationRequest;disabled?:boolean;onSubmit:(value:SimulationRequest)=>void}){
 const initial={...defaults,vehicle_family:defaults.vehicle_family==='uas'?`${defaults.uas?.vehicle_type??'multirotor'}-uas`:defaults.vehicle_family}
 const {register,handleSubmit,watch,formState:{errors}}=useForm<Fields,unknown,Output>({resolver:zodResolver(schema),defaultValues:initial as Fields})
 const family=watch('vehicle_family')
 return <form className="simulation-form" onSubmit={handleSubmit(value=>{
  if(value.vehicle_family==='commercial')onSubmit({...value,vehicle_family:'commercial'})
  else onSubmit({vehicle_family:'uas',route:undefined,aircraft:value.aircraft,flight_level:value.flight_level,cruise_mach:value.cruise_mach,mass_kg:value.mass_kg,time_step_seconds:value.time_step_seconds,uas:{vehicle_type:value.vehicle_family==='fixed-wing-uas'?'fixed-wing':'multirotor',waypoints:[{east_m:500,north_m:0,up_m:20}],speed_mps:value.vehicle_family==='fixed-wing-uas'?12:8,mass_kg:value.mass_kg,max_duration_s:120}})
 })}>
  <label><span>载具类别</span><select aria-label="载具类别" {...register('vehicle_family')}><option value="commercial">Commercial</option><option value="fixed-wing-uas">Fixed-wing UAS</option><option value="multirotor-uas">Multirotor UAS</option></select></label>
  {family==='commercial'&&<label className="route-field"><span>航路</span><textarea rows={3} {...register('route')}/>{errors.route&&<small>{errors.route.message}</small>}</label>}
  <div className="form-grid">
   {family==='commercial'&&<><label><span>机型</span><input {...register('aircraft')}/></label><label><span>巡航高度 FL</span><input type="number" {...register('flight_level')}/></label><label><span>巡航马赫数</span><input type="number" step="0.01" {...register('cruise_mach')}/></label></>}
   <label><span>初始质量 kg</span><input type="number" step="0.1" {...register('mass_kg')}/></label><label><span>时间步长 s</span><input type="number" step="0.5" {...register('time_step_seconds')}/></label>
  </div><button className="primary" disabled={disabled} type="submit">{disabled?'正在提交…':'开始轨迹计算'} <span>→</span></button>
 </form>
}
