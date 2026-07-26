import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { SimulationForm } from './SimulationForm'
import { FullStateChart } from './FullStateChart'
import type { SimulationRequest } from '../api/types'

vi.mock('echarts',()=>({init:()=>({setOption:vi.fn(),resize:vi.fn(),dispose:vi.fn()})}))

const base:SimulationRequest={vehicle_family:'uas',time_step_seconds:.01,seed:7,uas:{vehicle_type:'multirotor',dynamics:'six_dof_v1',waypoints:[{east_m:10,north_m:0,up_m:2}],mass_kg:.027,battery_capacity_c:1000}}
const platform={platform_id:'crazyflie_2_1_public_v1',model_id:'crazyflie_2_1_public_v1',name:'Crazyflie 2.1 public research model',vehicle_family:'uas',vehicle_type:'multirotor',dynamics:'six_dof_v1',capabilities:{trajectory:true,attitude:false,energy:false,sensors:false},experimental:true,implementation:'six_dof_v1',parameter_digest:'abc',parameter_coverage:{calibration_required:['battery.capacity_c']}}
const dataset={key:{domain:'uas-platform-parameters',source_id:'atp',dataset_id:'crazyflie_2_1_public_v1',version:'v1'},role:'runtime-authority',format:'json',schema:'platform-parameters-v1',source_revision:'x',content_digest:'d',file_count:1,size_bytes:1,license:{identifier:'GPL',access:'allowed',runtime_use:'allowed',redistribution:'allowed',derivatives:'allowed'},coverage:{platform_id:'crazyflie_2_1_public_v1'},quality:{},lineage:{parents:[]}}
const overlay={...dataset,key:{...dataset.key,domain:'uas-calibration-overlay'},role:'supplement',schema:'calibration-overlay-v1'}
const response=(x:unknown)=>Promise.resolve(new Response(JSON.stringify(x),{headers:{'Content-Type':'application/json'}}))
const wrap=(ui:React.ReactNode)=>render(<QueryClientProvider client={new QueryClient({defaultOptions:{queries:{retry:false}}})}>{ui}</QueryClientProvider>)

describe('platform product',()=>{
 afterEach(cleanup)
 beforeEach(()=>vi.restoreAllMocks())
 it('级联过滤、Crazyflie locking，并在缺 overlay 时给出具体 preflight',async()=>{const user=userEvent.setup();vi.spyOn(globalThis,'fetch').mockImplementation(input=>{const u=String(input);if(u.endsWith('/platforms'))return response({items:[platform]});if(u.endsWith('/platforms/crazyflie_2_1_public_v1'))return response(platform);if(u.endsWith('/compatible-data'))return response({platform_id:platform.platform_id,items:[dataset,overlay]});throw new Error(u)});const submit=vi.fn();wrap(<SimulationForm defaults={base} onSubmit={submit}/>);expect(await screen.findByRole('option',{name:/Crazyflie/})).toBeVisible();await user.selectOptions(screen.getByRole('combobox',{name:'平台注册项'}),platform.platform_id);expect(screen.getByLabelText('载具类别')).toBeDisabled();expect(screen.getByLabelText('动力学')).toBeDisabled();await user.click(screen.getByRole('button',{name:/开始轨迹计算/}));expect(await screen.findByRole('alert')).toHaveTextContent('battery.capacity_c');expect(submit).not.toHaveBeenCalled()})
 it('选择 overlay 后先校验 selection 再提交平台 provenance',async()=>{const user=userEvent.setup();const fetchMock=vi.spyOn(globalThis,'fetch').mockImplementation((input,init)=>{const u=String(input);if(u.endsWith('/platforms'))return response({items:[platform]});if(u.endsWith('/platforms/crazyflie_2_1_public_v1'))return response(platform);if(u.endsWith('/compatible-data'))return response({platform_id:platform.platform_id,items:[dataset,overlay]});if(u.endsWith('/data/selections/validate')){expect(init?.method).toBe('POST');return response({valid:true,bundle_digest:'bundle',conflicts:[],warnings:[]})}throw new Error(u)});const submit=vi.fn();wrap(<SimulationForm defaults={base} onSubmit={submit}/>);await screen.findByRole('option',{name:/Crazyflie/});await user.selectOptions(screen.getByRole('combobox',{name:'平台注册项'}),platform.platform_id);await user.click(await screen.findByRole('checkbox'));await user.click(screen.getByRole('button',{name:/开始轨迹计算/}));await waitFor(()=>expect(submit).toHaveBeenCalled());expect(submit.mock.calls[0][0].uas.platform_id).toBe(platform.platform_id);expect(fetchMock).toHaveBeenCalledWith('/api/v2/data/selections/validate',expect.anything())})
 it('全状态图提供能量、转子、wrench 与 map violation 分组',()=>{wrap(<FullStateChart page={{schema_version:'v1',units:{},frames:{},offset:0,limit:1,total:1,items:[{time_s:0,diagnostics:{bus_voltage_v:4,bus_current_a:2,rotors:[{rpm:1000,current_a:1,thrust_n:.1,map_query:{clamped:true}}]}}]}}/>);for(const name of ['Bus V / current','Per-rotor','Desired / achieved wrench','Map violations'])expect(screen.getByRole('tab',{name})).toBeVisible()})
})
