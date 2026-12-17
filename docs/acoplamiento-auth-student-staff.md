# Acoplamiento entre `auth` y `student_staff`

> **Estado:** Resuelto (Corte limpio implementado).
> **Contexto:** Surgió al implementar los modelos ORM del módulo `student_staff` (sección 2 del documento de modelos) y se resolvió desacoplando la gestión del laborante de `auth`.

## Regla de referencia

- `gestion-vinculacion-docs/backend/modules/auth.md`: *"`auth` no debe acoplarse ni depender de módulos de negocio operativos."*
- `gestion-vinculacion-docs/backend/conventions/repo-structure.md`: *"`auth` […] es transversal y otros módulos dependen de él, no al revés."*

Por esta regla, la relación ORM `StudentStaff → User` se mantiene **unidireccional**: `User` no declara `student_staff`.

---

## Solución Implementada (Corte Limpio)

Se aplicó la **Solución Recomendada**: cada dato y contrato HTTP se gestiona en el módulo dueño de su tabla.

### 1. Endpoints de Negocio en `student_staff` (`/api/student-staff`)

| Endpoint | Método | Guard | Responsabilidad |
| --- | --- | --- | --- |
| `/api/student-staff/status` | `GET` | Público | Comprobar operatividad del módulo. |
| `/api/student-staff/me` | `GET` | `auth_guard` | Obtener perfil completo y estado del laborante (`sin_perfil`, `pendiente`, `aprobado`, `rechazado`). |
| `/api/student-staff/profile` | `POST` | `auth_guard` | Registrar datos del laborante vinculados a la carrera en PostgreSQL. |
| `/api/student-staff/{staff_id}/status` | `PATCH` | `coordinator_guard` | Actualizar estado (`pendiente`, `aprobado`, `rechazado`) por ID numérico de laborante. |

### 2. Convención de Código Adoptada

- **Archivos**: Mantienen el prefijo del módulo `student_staff_*`:
  - `student_staff_schema.py`
  - `student_staff_repository.py`
  - `student_staff_service.py`
  - `student_staff_router.py`
- **Símbolos y Schemas en código**: Adoptan el prefijo `Staff*`:
  - `StaffProfileCreate`
  - `StaffProfileResponse`
  - `StaffStatusUpdate`
  - `StaffProfileStatus`
  - `StaffService`

### 3. Responsabilidad Pura en `auth`

- `GET /api/auth/verify` responde exclusivamente:
  ```json
  {
    "email": "laborante@ufromail.cl",
    "name": "Estudiante Laborante",
    "role": "laborante"
  }
  ```
- Si el rol es `laborante`, el frontend realiza la consulta a `GET /api/student-staff/me`.
- Se eliminaron de `auth` todos los endpoints y schemas residuales de laborante, evitando cualquier dependencia circular (`student_staff → auth` unidireccional y limpia).
