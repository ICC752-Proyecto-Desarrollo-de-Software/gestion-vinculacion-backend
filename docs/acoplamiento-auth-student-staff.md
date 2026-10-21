# Acoplamiento entre `auth` y `student_staff`

> **Estado:** problema identificado, pendiente de decisión.
> **Contexto:** surgió al implementar los modelos ORM del módulo `student_staff` (sección 2 del documento de modelos).

## Regla de referencia

- `gestion-vinculacion-docs/backend/modules/auth.md`: *"`auth` no debe acoplarse ni depender de módulos de negocio operativos."*
- `gestion-vinculacion-docs/backend/conventions/repo-structure.md`: *"`auth` […] es transversal y otros módulos dependen de él, no al revés."*

Por esta regla, la relación ORM `StudentStaff → User` se implementó **unidireccional**: `User` no declara `student_staff`. Si lo hiciera, los mappers de `auth` no podrían configurarse sin cargar el módulo de negocio.

## El problema

Hoy las dependencias van en un solo sentido, tal como exigen las reglas:

```text
student_staff ──depende de──▶ auth
  (usa User, usa los guards)
```

Pero `app/auth/routers/auth_router.py` tiene endpoints que trabajan con datos del laborante. Hoy devuelven datos simulados:

| Endpoint en `auth` | Qué necesitará al conectarse a la base de datos |
| --- | --- |
| `POST /auth/student/profile` | Crear una fila en `student_staff` y validar la carrera en `degrees` |
| `GET /auth/student/profile` | Leer `student_staff` |
| `PATCH /auth/student/{email}/status` | Cambiar `staff_status` |
| `GET /auth/verify` (`UserResponse.status`) | Saber si existe la fila (`sin_perfil`) o leer su estado |

Cuando se conecten, `auth` tendrá que importar modelos o servicios de `student_staff`. La flecha aparece entonces en ambos sentidos:

```text
student_staff ◀────▶ auth   ← dependencia circular
```

### Consecuencias

- **Se rompe la regla**: `auth` deja de ser transversal y pasa a depender de un módulo de negocio.
- **Imports circulares** en Python, que obligan a usar imports diferidos.
- **La responsabilidad sobre los datos queda confusa.** La tabla `student_staff` pertenece al módulo `student_staff`, pero quien la escribe es `auth`. Cada cambio en el perfil del laborante obligaría a tocar `auth`.

En pocas palabras: **esos endpoints están en el módulo equivocado**. La pregunta *"¿quién eres y qué rol tienes?"* le corresponde a `auth`. La pregunta *"¿cuál es tu perfil de laborante y en qué estado está?"* le corresponde a `student_staff`.

## Solución recomendada

**Que cada dato se gestione en el módulo dueño de su tabla.**

1. **Mover los endpoints de perfil y estado a `student_staff`.** Por ejemplo:
   - `POST /student-staff/profile`
   - `GET /student-staff/me`
   - `PATCH /student-staff/{id}/status`

   Seguirían protegidos con los guards de `auth` (`auth_guard`, `coordinator_guard`). Eso es `student_staff` dependiendo de `auth`, que está permitido.

2. **Mover también sus schemas.** `StudentProfileCreate`, `StudentStatusUpdate` y `StudentStatusEnum` pasan a `app/modules/student_staff/schemas/`.

3. **Que `auth` responda solo identidad y rol.** `GET /auth/verify` devuelve email, nombre y rol. Si el rol es `laborante`, el frontend llama a `GET /student-staff/me`, que responde:
   - el estado guardado si existe el perfil;
   - `sin_perfil` (por ejemplo, un 404 o `status: "sin_perfil"`) si no existe.

   Cuesta una llamada extra solo para los laborantes, y cada módulo queda desacoplado.

### Alternativa: inversión de dependencias

Sirve si el equipo quiere mantener `status` dentro de `/auth/verify`, con una sola llamada:

- `auth` define una interfaz, por ejemplo un `Protocol` `UserStatusProvider` con `get_status(user_id)`, sin saber quién la implementa.
- `student_staff` la implementa.
- La conexión entre ambas se hace en el punto de arranque de la aplicación (`app/main.py` o `app/api/router.py`).

Así `auth` sigue sin importar a `student_staff`. Funciona, pero agrega complejidad que hoy no hace falta, así que conviene usarla solo si la llamada extra es realmente un problema.

## Antes de escribir código

`auth.md` declara esos contratos HTTP como *"definitivos"*, así que moverlos es un **cambio de contrato**. Primero hay que:

1. Actualizar `auth.md`.
2. Crear la documentación del módulo `student_staff`.
3. Avisar al frontend.

El código va después.
